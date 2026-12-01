"""The ecosystem scan: a list of real MCP servers, an image per server, results kept private.

``tools/ecosystem-scan`` drives it; this module holds the parts that can be tested without Docker:
reading ``scan/servers.toml``, writing each server's Dockerfile, aggregating results so nothing
identifies a server, and drafting the private reports to maintainers.

Safety: a package is installed **inside its image at build time** (the only step with network);
the server then runs with ``--mode sandbox`` (no network, read-only root, unprivileged). Its code
never runs on the host.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

NODE_IMAGE = "node:24-bookworm-slim"
PYTHON_IMAGE = "python:3.12-slim"
ECOSYSTEMS = ("npm", "pypi", "local")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
# An exact release (1.2.3, 2026.11.27, 1.0.0-rc.1), never a range or a tag such as "latest".
_VERSION = re.compile(r"\d+(\.\d+)+([-+][A-Za-z0-9.]+)?")
_PACKAGE = re.compile(r"(@[a-z0-9-]+/)?[A-Za-z0-9._-]+")
DISCLOSURE_DAYS = 90
SERIOUS = ("critical", "high", "medium")


@dataclass(frozen=True)
class Server:
    id: str
    ecosystem: str  # npm | pypi | local (a folder copied into the image: tests, proving ground)
    package: str
    version: str
    command: list[str]
    maintainer: str = ""  # where a private report goes (a security policy URL)
    apt: list[str] = field(default_factory=list)  # system packages the server needs
    setup: list[str] = field(default_factory=list)  # RUN lines at build time (fixtures)
    env: dict[str, str] = field(default_factory=dict)  # ENV in the image
    notes: str = ""

    def image_tag(self) -> str:
        return f"mcp-touchstone-scan-{self.id}:{self.version}".lower()


def load_servers(path: Path) -> list[Server]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    servers = []
    for number, entry in enumerate(data.get("server", []), start=1):
        where = f"{path.name} server #{number}"
        try:
            server = Server(
                id=entry["id"],
                ecosystem=entry["ecosystem"],
                package=entry["package"],
                version=str(entry["version"]),
                command=list(entry["command"]),
                maintainer=entry.get("maintainer", ""),
                apt=list(entry.get("apt", [])),
                setup=list(entry.get("setup", [])),
                env=dict(entry.get("env", {})),
                notes=entry.get("notes", ""),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"{where}: missing or wrong field {exc}") from exc
        # The values end up in a Dockerfile: allow only plain names and versions.
        if not _ID.fullmatch(server.id):
            raise ValueError(f"{where}: id must be lowercase letters, digits and hyphens")
        if server.ecosystem not in ECOSYSTEMS:
            raise ValueError(f"{where}: ecosystem must be one of {', '.join(ECOSYSTEMS)}")
        if server.ecosystem != "local" and not (
            _PACKAGE.fullmatch(server.package) and _VERSION.fullmatch(server.version)
        ):
            raise ValueError(f"{where}: package and exact version must be plain names")
        if not server.command or not all(isinstance(c, str) and c for c in server.command):
            raise ValueError(f"{where}: command must be a non-empty list of strings")
        if any(not re.fullmatch(r"[a-z0-9.+-]+", p) for p in server.apt):
            raise ValueError(f"{where}: apt packages must be plain names")
        texts = [*server.setup, *server.env.values(), *server.env.keys(), *server.command]
        if any("\n" in t or "\r" in t for t in texts):
            raise ValueError(f"{where}: no line breaks in setup, env or command")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) for k in server.env):
            raise ValueError(f"{where}: env names must be plain variable names")
        if server.ecosystem == "local":
            local = Path(server.package)
            if local.is_absolute() or ".." in local.parts:
                raise ValueError(f"{where}: a local package must be a folder inside the repository")
        servers.append(server)
    ids = [s.id for s in servers]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path.name}: server ids must be unique")
    return servers


def dockerfile(server: Server) -> str:
    """The image for one server: the package at its exact version, plus its fixtures."""
    base = NODE_IMAGE if server.ecosystem == "npm" else PYTHON_IMAGE
    lines = [f"FROM {base}"]
    if server.apt:
        lines.append(
            "RUN apt-get update && apt-get install -y --no-install-recommends "
            + " ".join(server.apt)
            + " && rm -rf /var/lib/apt/lists/*"
        )
    if server.ecosystem == "npm":
        lines.append(f"RUN npm install -g --no-fund --no-audit {server.package}@{server.version}")
    elif server.ecosystem == "pypi":
        lines.append(f"RUN pip install --no-cache-dir {server.package}=={server.version}")
    else:
        lines += ["COPY server /opt/server", "WORKDIR /opt/server"]
    lines += [f"RUN {step}" for step in server.setup]
    lines += [f"ENV {key}={value}" for key, value in sorted(server.env.items())]
    return "\n".join(lines) + "\n"


# -- results --------------------------------------------------------------------------------------


@dataclass
class ServerOutcome:
    server: Server
    report: dict[str, Any] | None  # the JSON report, None when the server could not be tested
    exit_code: int
    error: str = ""

    def failing(self) -> list[dict[str, Any]]:
        if self.report is None:
            return []
        return [o for o in self.report["outcomes"] if o["status"] == "failed"]

    def disclosable(self) -> list[dict[str, Any]]:
        """Findings a maintainer should hear about privately before anyone else: anything in
        the security suite, and crashes or hangs (high robustness / failure findings)."""
        found = []
        for outcome in self.failing():
            for finding in outcome["findings"]:
                security = outcome["suite"] == "security" and finding["severity"] in (
                    "critical",
                    "high",
                    "medium",
                )
                breaks = outcome["suite"] in ("robustness", "failure") and finding["severity"] in (
                    "critical",
                    "high",
                )
                if security or breaks:
                    found.append({**finding, "check": outcome["id"], "title": outcome["title"]})
        return found


def aggregate(outcomes: list[ServerOutcome], *, version: str, date: str) -> str:
    """Counts only: which checks fail how often. No server is named or lettered; with a small,
    public list of servers, even "server A" rows could be matched to a project."""
    tested = [o for o in outcomes if o.report is not None]
    per_check: Counter[str] = Counter()  # servers with a finding of medium or higher
    titles: dict[str, str] = {}
    suites: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    for outcome in tested:
        failing = outcome.failing()
        serious = set()
        for item in failing:
            titles[item["id"]] = item["title"]
            for finding in item["findings"]:
                severities[finding["severity"]] += 1
            if any(f["severity"] in SERIOUS for f in item["findings"]):
                per_check[item["id"]] += 1
                serious.add(item["suite"])
        for suite in serious:
            suites[suite] += 1
    clean = sum(1 for o in tested if not o.failing())
    lines = [
        "> **Hold:** do not publish this until the private reports from this scan have been sent "
        "to the",
        "> maintainers. The server list is public and short, so even counts point at projects.",
        "",
        f"# Ecosystem scan, {date}",
        "",
        f"mcp-touchstone {version}, `--mode sandbox` (no network, read-only root). "
        f"Servers tested: **{len(tested)}** of {len(outcomes)} listed; "
        f"with no failing check: **{clean}**.",
        "",
        "Selection, isolation and the disclosure policy: [scan/README.md](README.md). Results are "
        "aggregated on purpose: specific findings go to maintainers privately first, with "
        f"{DISCLOSURE_DAYS} days before any specific mention.",
        "",
        "Counts are per server and include only findings of medium severity or higher. Servers "
        "built on the same SDK can share one cause, so a count is not a number of independent "
        "bugs.",
        "",
        "## Servers failing each check",
        "",
        "| Check | Servers failing it |",
        "|---|---|",
        *[
            f"| {check} {titles[check]} | {count} of {len(tested)} |"
            for check, count in sorted(per_check.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "",
        "## Servers with a medium-or-higher finding, by suite",
        "",
        "| Suite | Servers |",
        "|---|---|",
        *[f"| {suite} | {count} of {len(tested)} |" for suite, count in sorted(suites.items())],
        "",
        "## Findings by severity (all servers)",
        "",
        "| Severity | Findings |",
        "|---|---|",
        *[
            f"| {sev} | {severities[sev]} |"
            for sev in ("critical", "high", "medium", "low", "info")
            if severities[sev]
        ],
        "",
    ]
    return "\n".join(lines)


def disclosure_draft(outcome: ServerOutcome, *, version: str, today: dt.date) -> str | None:
    findings = outcome.disclosable()
    if not findings:
        return None
    server = outcome.server
    deadline = today + dt.timedelta(days=DISCLOSURE_DAYS)
    items = "\n".join(
        f"- **{f['check']}** ({f['title']}), {f['severity']}: {f['message']}"
        + (f"\n  Evidence: `{f['evidence'][:300]}`" if f.get("evidence") else "")
        for f in findings
    )
    command = " ".join(server.command)
    return f"""# DRAFT (not sent): private report for {server.package} {server.version}

To: {server.maintainer or "(find the project's security contact before sending)"}
Subject: Possible issues found in {server.package} {server.version} by an automated MCP test

Hello,

While testing MCP servers with mcp-touchstone {version} (an open-source conformance, robustness
and security tester), we found the following in {server.package} {server.version}. The server ran
in an isolated container (no network, read-only file system), started as `{command}`.

{items}

How to reproduce, as we did (mcp-touchstone is not published yet; we can send the exact build):

```dockerfile
{dockerfile(server).rstrip()}
```

```bash
docker build -t scan-{server.id} .
mcp-touchstone run --mode sandbox --sandbox-image scan-{server.id} --sandbox-mount none -- {command}
```

We have not shared these details with anyone. We plan to mention them publicly no earlier than
{deadline.isoformat()} ({DISCLOSURE_DAYS} days from today), or earlier if you tell us they are
fixed and released. Aggregate statistics without project names may be published before that.
If any of this is intended behaviour, we would be glad to hear why, so the check can improve.

Thank you for maintaining {server.package}.
"""
