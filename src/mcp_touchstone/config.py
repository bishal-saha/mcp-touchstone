"""``mcp-touchstone.toml``: run options and accepted findings, kept next to the server's code.

```toml
[run]
command = ["python", "server.py"]        # or: url = "http://127.0.0.1:8000/mcp"
fail_on = "medium"
suites = ["conformance", "security"]
allow_tools = ["get_weather"]
headers = { Authorization = "Bearer ${MCP_TOKEN}" }   # values from the environment only
reports = { sarif = "mcp-touchstone.sarif" }

[[ignore]]
check = "MCP-SEC-004"
match = "tool 'read_file'"               # optional: a piece of the finding's message
reason = "read_file exists to read any file the user names"
```

Rules: unknown keys are errors (a typo must not silently turn a setting off); every ``[[ignore]]``
needs a non-empty ``reason``; header values may only come from ``${ENV_VAR}`` (a token must never
be committed), and a variable that is not set is an error. The command line wins over the file.
``--i-own-this-server`` and ``--with-official`` stay command-line only: they are a per-run
acknowledgement, not a setting.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_NAME = "mcp-touchstone.toml"
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# key → (expected Python type(s), description for errors)
RUN_KEYS: dict[str, tuple[type | tuple[type, ...], str]] = {
    "command": (list, "a list of strings"),
    "url": (str, "a string"),
    "profile": (str, "auto, modern or legacy"),
    "timeout": ((int, float), "a number of seconds"),
    "fail_on": (str, "info, low, medium, high or critical"),
    "mode": (str, "safe or sandbox"),
    "allow_tools": (list, "a list of tool names"),
    "suites": (list, "a list of suite names"),
    "fuzz_budget": (int, "a whole number"),
    "judge": (str, "off, mock or claude"),
    "judge_model": (str, "a model id"),
    "judge_budget_usd": ((int, float), "a number of US dollars"),
    "pins": (str, "a file path"),
    "baseline": (str, "a file path"),
    "sandbox_image": (str, "a Docker image"),
    "sandbox_mount": (str, "a folder or 'none'"),
    "sarif_location": (str, "a file path"),
    "headers": (dict, "a table of header names to values"),
    "reports": (dict, "a table of format to file path"),
}
CHOICES = {
    "profile": {"auto", "modern", "legacy"},
    "fail_on": {"info", "low", "medium", "high", "critical"},
    "mode": {"safe", "sandbox"},
    "judge": {"off", "mock", "claude"},
}


class ConfigError(ValueError):
    """The config file is invalid; the message says where and why."""


@dataclass(frozen=True)
class Ignore:
    check: str
    reason: str
    match: str | None = None

    def covers(self, check_id: str, message: str) -> bool:
        return self.check == check_id and (self.match is None or self.match in message)


@dataclass
class Config:
    path: Path | None = None
    run: dict[str, Any] = field(default_factory=dict)
    ignores: list[Ignore] = field(default_factory=list)


def find_config(explicit: Path | None, cwd: Path | None = None) -> Path | None:
    if explicit is not None:
        return explicit
    candidate = (cwd or Path.cwd()) / DEFAULT_NAME
    return candidate if candidate.is_file() else None


_HEADER_VALUE = re.compile(r"(?:[A-Za-z][A-Za-z0-9-]* )?\$\{[A-Za-z_][A-Za-z0-9_]*\}")
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")


def expand_header(name: str, value: str, environ: dict[str, str] | os._Environ[str]) -> str:
    """Header values come from the environment: ``"${API_KEY}"`` or ``"Bearer ${MCP_TOKEN}"``
    (one scheme word, then one variable: no literal text that could be a secret)."""
    if not _HEADER_NAME.fullmatch(name):
        raise ConfigError(f"headers: {name!r} is not a valid header name")
    if not _HEADER_VALUE.fullmatch(value.strip()):
        raise ConfigError(
            f"headers.{name}: write the value as ${{ENV_VAR}} (for example "
            f'"Bearer ${{MCP_TOKEN}}"), so no credential is ever committed with the config'
        )

    def lookup(match: re.Match[str]) -> str:
        variable = match.group(1)
        if variable not in environ:
            raise ConfigError(f"headers.{name}: environment variable {variable} is not set")
        return environ[variable]

    expanded = _ENV.sub(lookup, value.strip())
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in expanded):
        raise ConfigError(f"headers.{name}: the value contains a control character")
    return expanded


def _check_run(run: dict[str, Any], environ: dict[str, str] | os._Environ[str]) -> dict[str, Any]:
    unknown = set(run) - set(RUN_KEYS)
    if unknown:
        raise ConfigError(
            f"[run] has unknown key(s): {', '.join(sorted(unknown))}; "
            f"known: {', '.join(sorted(RUN_KEYS))}"
        )
    checked: dict[str, Any] = {}
    for key, value in run.items():
        kind, described = RUN_KEYS[key]
        if isinstance(value, bool) or not isinstance(value, kind):
            raise ConfigError(f"[run] {key} must be {described}")
        if key in CHOICES and value not in CHOICES[key]:
            raise ConfigError(f"[run] {key} must be {described}, not {value!r}")
        if isinstance(value, list) and not all(isinstance(v, str) and v for v in value):
            raise ConfigError(f"[run] {key} must be {described}")
        if key == "headers" and isinstance(value, dict):
            value = {str(k): expand_header(str(k), str(v), environ) for k, v in value.items()}
        if key == "reports" and isinstance(value, dict):
            if not all(isinstance(v, str) and v for v in value.values()):
                raise ConfigError("[run] reports must map a format to a file path")
        checked[key] = value
    if "command" in checked and "url" in checked:
        raise ConfigError("[run] give either command or url, not both")
    for key, low in (("timeout", 0.1), ("fuzz_budget", 0), ("judge_budget_usd", 0)):
        if key in checked and checked[key] < low:
            raise ConfigError(f"[run] {key} must be at least {low}")
    return checked


PATH_KEYS = ("pins", "baseline")


def resolve_paths(config: Config) -> None:
    """Files named in the config file are relative to the file's folder, not to wherever the
    command runs: ``pins``, ``baseline`` and every ``reports`` path. (``command`` still runs in
    the current folder, and ``sarif_location`` is relative to the repository root, the current
    folder in CI, because that is what code scanning expects.)"""
    if config.path is None:
        return
    base = config.path.parent
    for key in PATH_KEYS:
        if key in config.run:
            config.run[key] = str(base / config.run[key])
    if "reports" in config.run:
        config.run["reports"] = {k: str(base / v) for k, v in config.run["reports"].items()}


def _check_ignores(entries: Any) -> list[Ignore]:
    if not isinstance(entries, list):
        raise ConfigError("ignore must be an array of tables: [[ignore]]")
    ignores = []
    for number, entry in enumerate(entries, start=1):
        where = f"[[ignore]] #{number}"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a table")
        unknown = set(entry) - {"check", "reason", "match"}
        if unknown:
            raise ConfigError(f"{where} has unknown key(s): {', '.join(sorted(unknown))}")
        check, reason, match = entry.get("check"), entry.get("reason"), entry.get("match")
        if not isinstance(check, str) or not re.fullmatch(
            r"MCP-[A-Z]{3,4}-\d{3}|official:.+", check
        ):
            raise ConfigError(f"{where} needs check = an id such as MCP-SEC-004")
        if not isinstance(reason, str) or not reason.strip():
            raise ConfigError(f"{where} ({check}) needs a reason: why is this finding accepted?")
        if match is not None and (not isinstance(match, str) or not match):
            raise ConfigError(f"{where} ({check}) match must be a non-empty string")
        ignores.append(Ignore(check, reason.strip(), match))
    return ignores


def load_config(path: Path, environ: dict[str, str] | os._Environ[str] | None = None) -> Config:
    environ = os.environ if environ is None else environ
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    unknown = set(data) - {"run", "ignore"}
    if unknown:
        raise ConfigError(f"{path}: unknown section(s): {', '.join(sorted(unknown))}")
    run = data.get("run", {})
    if not isinstance(run, dict):
        raise ConfigError("[run] must be a table")
    config = Config(
        path=path, run=_check_run(run, environ), ignores=_check_ignores(data.get("ignore", []))
    )
    resolve_paths(config)
    return config
