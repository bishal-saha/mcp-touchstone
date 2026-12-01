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
import os
import re
import shutil
import signal
import subprocess
import sys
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
    """Run the suite in its own process group; on timeout kill the whole group.

    ``npx`` starts ``node`` as a child. Killing only ``npx`` would leave ``node`` calling the
    server's tools after we report a timeout, so the whole group goes.
    """
    process = await anyio.open_process(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=sys.platform != "win32",
    )
    chunks: list[bytes] = []

    async def drain() -> None:
        if process.stdout is not None:
            async for chunk in process.stdout:
                chunks.append(chunk)

    try:
        with anyio.fail_after(timeout):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(drain)
                await process.wait()
    except TimeoutError:
        with anyio.CancelScope(shield=True):
            _kill_group(process.pid)
            await process.wait()
        raise
    finally:
        with anyio.CancelScope(shield=True):
            await process.aclose()
    return process.returncode or 0, b"".join(chunks).decode(errors="replace")


def _kill_group(pid: int) -> None:
    try:
        if sys.platform != "win32":
            os.killpg(pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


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
    if package.startswith("-"):
        return [_error(f"not an npm package name: {package!r}")]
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
            # Keep what finished before the timeout; say that the rest did not run.
            partial = parse_results(Path(out))
            return [*partial, _error(f"the official suite did not finish within {timeout:g} s")]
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
