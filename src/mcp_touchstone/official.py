"""Run the official MCP conformance suite and fold its results into the report.

The official suite (``modelcontextprotocol/conformance``) is the authority on protocol conformance
for SDK authors. mcp-touchstone does not compete with it: ``--with-official`` runs it against the
same HTTP server and shows its checks next to ours, in suite ``official``.

Two things to know, both shown in the report:

* the official suite **calls tools** (and expects fixture behaviour from the SDKs' "everything
  server"), so it needs ``--i-own-this-server``, and a plain server fails some scenarios that only
  a fixture server can pass;
* scenarios the suite itself does not score for a revision (extensions, pending) are reported as
  ``info``, never as failures.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import anyio

from mcp_touchstone.checks import Finding, Outcome, Severity, Status

OFFICIAL_PACKAGE = "@modelcontextprotocol/conformance@0.2.0-alpha.12"
OFFICIAL_TIMEOUT = 900.0

Runner = Callable[[list[str], float], Awaitable[tuple[int, str]]]

_SCENARIO_DIR = re.compile(r"^server-(?P<scenario>.+?)-\d{4}-\d{2}-\d{2}T[\d-]+Z$")
_NOT_SCORED = re.compile(r"^\s*\S+\s+(?P<scenario>[\w.-]+)\s+\((?P<reason>[\w-]+)\)\s*$")
_SEVERITY = {"FAILURE": Severity.MEDIUM, "WARNING": Severity.LOW}


async def _run_process(command: list[str], timeout: float) -> tuple[int, str]:
    with anyio.fail_after(timeout):
        result = await anyio.run_process(command, check=False, stderr=subprocess.STDOUT)
    return result.returncode, result.stdout.decode(errors="replace")


def _error(reason: str) -> Outcome:
    return Outcome(
        "OFFICIAL", "official conformance suite", "official", Status.ERROR, reason=reason
    )


async def run_official(
    url: str,
    *,
    version: str,
    package: str = OFFICIAL_PACKAGE,
    timeout: float = OFFICIAL_TIMEOUT,
    runner: Runner | None = None,
) -> list[Outcome]:
    """Run the official suite against ``url`` for spec ``version``; never raises."""
    if runner is None:
        if shutil.which("npx") is None:
            return [_error("npx was not found; install Node.js to use --with-official")]
        runner = _run_process
    with tempfile.TemporaryDirectory(prefix="mcp-touchstone-official-") as out:
        command = [
            "npx",
            "-y",
            package,
            "server",
            "--url",
            url,
            "--requirements",
            version,
            "-o",
            out,
        ]
        try:
            _code, output = await runner(command, timeout)
        except TimeoutError:
            return [_error(f"the official suite did not finish within {timeout:g} s")]
        except OSError as exc:
            return [_error(f"could not run the official suite: {exc}")]
        outcomes = parse_results(Path(out), not_scored=not_scored(output))
    if not outcomes:
        tail = " | ".join(output.strip().splitlines()[-3:])
        return [_error(f"the official suite produced no results: {tail[:300]}")]
    return outcomes


def not_scored(output: str) -> dict[str, str]:
    """Scenarios the suite ran but does not score, from its "Not scored for ..." block."""
    scenarios: dict[str, str] = {}
    inside = False
    for line in output.splitlines():
        if line.startswith("Not scored for"):
            inside = True
        elif inside and (match := _NOT_SCORED.match(line)):
            scenarios[match["scenario"]] = match["reason"]
        elif inside and line.strip():
            inside = False
    return scenarios


def parse_results(directory: Path, *, not_scored: dict[str, str] | None = None) -> list[Outcome]:
    not_scored = not_scored or {}
    outcomes: list[Outcome] = []
    for path in sorted(directory.rglob("checks.json")):
        match = _SCENARIO_DIR.match(path.parent.name)
        scenario = match["scenario"] if match else path.parent.name
        try:
            checks = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for check in checks if isinstance(checks, list) else []:
            if isinstance(check, dict):
                outcomes.append(_outcome(scenario, check, not_scored.get(scenario)))
    return outcomes


def _outcome(scenario: str, check: dict[str, Any], unscored_reason: str | None) -> Outcome:
    check_id = f"OFFICIAL:{scenario}:{check.get('id', '?')}"
    title = str(check.get("description") or check.get("name") or check.get("id") or "?")
    status = str(check.get("status", "")).upper()
    outcome = Outcome(check_id, title, "official", Status.SKIPPED)
    if status == "SUCCESS":
        outcome.status = Status.PASSED
    elif status in _SEVERITY:
        severity = Severity.INFO if unscored_reason else _SEVERITY[status]
        message = str(check.get("errorMessage") or title)
        if unscored_reason:
            message += f" (not scored by the official suite: {unscored_reason})"
        refs = check.get("specReferences") or []
        url = refs[0].get("url", "") if refs and isinstance(refs[0], dict) else ""
        outcome.status = Status.FAILED
        outcome.findings = [Finding(check_id, severity, message, evidence=str(url))]
    else:
        outcome.reason = f"official status {status or 'unknown'}"
    return outcome
