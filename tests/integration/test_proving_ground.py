"""Run mcp-touchstone against every proving-ground server and compare with the expectations."""

import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml

from mcp_touchstone.checks import Status
from mcp_touchstone.report import RunFailed, Target, run_target

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

ROOT = Path(__file__).resolve().parents[2] / "proving-ground"
EXPECTED: dict[str, Any] = yaml.safe_load((ROOT / "expected-findings.yaml").read_text())["servers"]


def test_every_server_has_an_expectation() -> None:
    servers = {p.stem for p in (ROOT / "servers").glob("*.py") if not p.stem.startswith("_")}
    assert servers == set(EXPECTED)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def http_server(name: str) -> Iterator[str]:
    """Start an HTTP proving-ground server on a free port; yield its MCP URL."""
    port = free_port()
    script = str(ROOT / "servers" / f"{name}.py")
    process = subprocess.Popen([sys.executable, script, "--port", str(port)])
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.parametrize("name", sorted(EXPECTED))
async def test_server_matches_expectation(name: str) -> None:
    expected = EXPECTED[name]
    if expected.get("transport") == "http":
        with http_server(name) as url:
            await check(Target(url=url, headers=expected.get("headers")), expected)
    else:
        await check(
            Target(command=[sys.executable, str(ROOT / "servers" / f"{name}.py")]), expected
        )


async def check(target: Target, expected: dict[str, Any]) -> None:
    if expected["era"] == "negotiation_error":
        with pytest.raises(RunFailed):
            await run_target(target, timeout=1)
        return
    report = await run_target(target, timeout=5)
    assert report.negotiation.era.value == expected["era"]
    failing = {o.check_id for o in report.outcomes if o.status is Status.FAILED}
    errors = [o for o in report.outcomes if o.status is Status.ERROR]
    assert failing == set(expected["failing"])
    assert errors == []
    if "skipped" in expected:
        skipped = {o.check_id for o in report.outcomes if o.status is Status.SKIPPED}
        assert skipped == set(expected["skipped"])
    # Safe by default: tools/call only for tools the server marks readOnlyHint.
    read_only = {
        t.get("name")
        for t in report.inventory.tools
        if (t.get("annotations") or {}).get("readOnlyHint") is True
    }
    assert set(report.tool_calls) <= read_only
