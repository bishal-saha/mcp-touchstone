import io
import sys
from pathlib import Path

import pytest
from rich.console import Console

from mcp_touchstone.checks import Finding, Outcome, Severity, Status
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.report import Report, Target, run_target
from mcp_touchstone.report.terminal import render_terminal, safe_text
from mcp_touchstone.session import Negotiation

pytestmark = pytest.mark.anyio

ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]


def report(*outcomes: Outcome) -> Report:
    return Report(
        tool_version="0.1.0",
        target="python server.py",
        transport="stdio",
        negotiation=Negotiation(
            era=Era.MODERN,
            version="2026-07-28",
            capabilities={"tools": {}},
            server_info={"name": "echo", "version": "1"},
            evidence=["server/discover answered, so the server is modern; using 2026-07-28"],
        ),
        inventory=Inventory(
            tools=[{"name": "get_weather", "description": "Weather now.\nMore text."}]
        ),
        outcomes=list(outcomes),
        calls={"server/discover": 1, "tools/list": 1},
    )


def failed(severity: Severity) -> Outcome:
    finding = Finding("MCP-TEST-001", severity, "bad thing", "evidence line")
    return Outcome("MCP-TEST-001", "a test check", "test", Status.FAILED, [finding])


def passed() -> Outcome:
    return Outcome("MCP-TEST-002", "another check", "test", Status.PASSED)


def render(r: Report) -> str:
    console = Console(file=io.StringIO(), width=100, no_color=True, record=True)
    render_terminal(r, console)
    return console.export_text()


def test_exit_code_thresholds() -> None:
    assert report(passed()).exit_code(Severity.HIGH) == 0
    assert report(failed(Severity.MEDIUM)).exit_code(Severity.HIGH) == 0
    assert report(failed(Severity.MEDIUM)).exit_code(Severity.MEDIUM) == 1
    assert report(failed(Severity.CRITICAL)).exit_code(Severity.HIGH) == 1
    assert report(failed(Severity.LOW), failed(Severity.HIGH)).worst_severity() is Severity.HIGH
    assert report(passed()).worst_severity() is None


def test_terminal_output_has_the_essentials() -> None:
    text = render(report(passed(), failed(Severity.HIGH)))
    for expected in [
        "python server.py",
        "2026-07-28 (modern)",
        "echo 1",
        "server/discover answered",
        "get_weather",
        "Weather now.",
        "MCP-TEST-001",
        "bad thing",
        "evidence line",
        "server/discover x1",
        "no tools were called",
        "1 passed, 1 failed",
    ]:
        assert expected in text, expected
    assert "More text." not in text  # only the first line of a description


def test_server_text_cannot_inject_markup_or_escape_codes() -> None:
    r = report(passed())
    r.inventory.tools = [{"name": "[bold red]x[/]", "description": "\x1b[2J\x1b[31mred\x07"}]
    text = render(r)
    assert "[bold red]x[/]" in text
    assert "\x1b" not in text
    assert "\x07" not in text


def test_safe_text_replaces_control_characters() -> None:
    assert safe_text("a\x1bb\tc\x9bd") == "a\ufffdb\tc\ufffdd"


async def test_run_target_against_echo_server() -> None:
    r = await run_target(Target(command=ECHO), profile="auto", timeout=5)
    assert r.negotiation.era is Era.MODERN
    assert [t["name"] for t in r.inventory.tools] == ["get_weather"]
    # Safe by default: only discovery, listing, read-only gets and deliberately unknown methods.
    safe = {
        "server/discover",
        "tools/list",
        "resources/list",
        "resources/templates/list",
        "resources/read",
        "prompts/list",
        "prompts/get",
        "mcp-touchstone/no-such-method",
    }
    assert set(r.calls) <= safe
    assert r.calls["server/discover"] == 2  # negotiation + the MCP-CONF-002 version probe
    statuses = {o.check_id: o.status for o in r.outcomes}
    assert statuses["MCP-CONF-001"] is Status.PASSED
    assert statuses["MCP-TRAN-001"] is Status.PASSED
    assert {o.status for o in r.outcomes} <= {Status.PASSED, Status.SKIPPED}
