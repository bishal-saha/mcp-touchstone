"""The official MCP Python SDK (mcp 2.3.0, dual-era) as the real-world reference server."""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from mcp_touchstone.checks import Status
from mcp_touchstone.protocol import Era
from mcp_touchstone.report import OfficialOptions, Report, Target, run_target

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SERVER = str(Path(__file__).with_name("sdk_server.py"))

# Real findings in the official SDK (mcp 2.3.0), confirmed from raw replies on 2026-12-01:
# - MCP-CONF-012: MCPServer ignores an invalid cursor and returns the full tools/list again.
# - MCP-CONF-014: prompts/get for an unknown name raises ValueError, sent as -32603 "Internal
#   server error" (modern) or code 0 (legacy) instead of -32602.
# And about our sample server (sdk_server.py), not the SDK itself:
# - MCP-SCHM-008: the SDK builds the schema from type hints, so the required "city" parameter has
#   no description.
# - MCP-SCHM-006: the sample tool has no annotations (no readOnlyHint).
# If an SDK upgrade fixes or adds one, this set must be updated on purpose.
SDK_KNOWN_FINDINGS = {"MCP-CONF-012", "MCP-CONF-014", "MCP-SCHM-006", "MCP-SCHM-008"}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def http_url() -> Iterator[str]:
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, SERVER, "http", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                httpx.get(url, timeout=0.5)
                break
            except httpx.TransportError:
                time.sleep(0.2)
        else:
            pytest.fail("SDK HTTP server did not start")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def assert_inventory(report: Report) -> None:
    assert report.negotiation.server_info is not None
    assert report.negotiation.server_info["name"] == "touchstone-sdk-reference"
    assert [t["name"] for t in report.inventory.tools] == ["get_weather"]
    assert [p["name"] for p in report.inventory.prompts] == ["forecast_prompt"]
    assert report.inventory.notes == []
    failing = {o.check_id for o in report.outcomes if o.status is Status.FAILED}
    assert failing == SDK_KNOWN_FINDINGS
    assert not [o for o in report.outcomes if o.status is Status.ERROR]
    assert "tools/call" not in report.calls


async def test_stdio_auto_is_modern() -> None:
    report = await run_target(Target(command=[sys.executable, SERVER]), timeout=15)
    assert (report.negotiation.era, report.negotiation.version) == (Era.MODERN, "2026-07-28")
    assert_inventory(report)
    statuses = {o.check_id: o.status for o in report.outcomes}
    assert statuses["MCP-CONF-001"] is Status.PASSED


async def test_stdio_legacy_profile() -> None:
    report = await run_target(
        Target(command=[sys.executable, SERVER]), profile="legacy", timeout=15
    )
    assert (report.negotiation.era, report.negotiation.version) == (Era.LEGACY, "2025-11-25")
    assert_inventory(report)


async def test_http_auto_is_modern(http_url: str) -> None:
    report = await run_target(Target(url=http_url), timeout=15)
    assert report.negotiation.era is Era.MODERN
    assert_inventory(report)


async def test_http_legacy_profile(http_url: str) -> None:
    report = await run_target(Target(url=http_url), profile="legacy", timeout=15)
    assert report.negotiation.era is Era.LEGACY
    assert_inventory(report)
    assert report.calls.get("HTTP DELETE") == 1  # the legacy session was ended


@pytest.mark.skipif(
    os.environ.get("RUN_OFFICIAL") != "1",
    reason="needs Node.js and network access to npm; run with RUN_OFFICIAL=1",
)
async def test_with_official_suite(http_url: str) -> None:
    report = await run_target(Target(url=http_url), timeout=15, official=OfficialOptions())
    official = [o for o in report.outcomes if o.suite == "official"]
    assert sum(o.status is Status.PASSED for o in official) > 50
    assert not [o for o in official if o.status is Status.ERROR]


async def test_pydantic_schemas_raise_no_schema_findings() -> None:
    probe = str(Path(__file__).with_name("pydantic_server.py"))
    report = await run_target(Target(command=[sys.executable, probe]), suites=["schema"])
    failing = [
        (o.check_id, [f.message for f in o.findings])
        for o in report.outcomes
        if o.status is Status.FAILED
    ]
    assert failing == []


async def test_pydantic_tools_survive_and_reject_bad_input() -> None:
    probe = str(Path(__file__).with_name("pydantic_server.py"))
    report = await run_target(Target(command=[sys.executable, probe]), suites=["robustness"])
    outcomes = {o.check_id: o for o in report.outcomes}
    assert outcomes["MCP-ROB-002"].status is Status.PASSED, outcomes["MCP-ROB-002"].findings
    assert set(report.tool_calls) == {"get_forecast", "list_cities"}  # both are readOnlyHint
