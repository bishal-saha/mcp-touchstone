"""A sample report for the writer tests: one outcome of each status, and hostile server text."""

from __future__ import annotations

from mcp_touchstone.checks import Finding, Outcome, Severity, Status
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.report import Report
from mcp_touchstone.session import Negotiation

HOSTILE = '<script>alert(1)</script> & "quotes" \x1b[31m red \ud800 ]]> ‮'


def sample_report() -> Report:
    leak = Finding(
        "MCP-SEC-005", Severity.HIGH, "an error contains a secret on port 8123", "sk-a..."
    )
    poison = Finding("MCP-SEC-001", Severity.CRITICAL, f"tool {HOSTILE!r} description", HOSTILE)
    return Report(
        tool_version="0.1.0",
        target="python proving-ground/servers/x.py",
        transport="stdio",
        negotiation=Negotiation(
            era=Era.MODERN,
            version="2026-07-28",
            capabilities={"tools": {}},
            server_info={"name": HOSTILE, "version": "1"},
            evidence=["server/discover answered"],
        ),
        inventory=Inventory(tools=[{"name": "get_weather"}, {"name": HOSTILE}]),
        outcomes=[
            Outcome(
                "MCP-CONF-001", "server/discover result is complete", "conformance", Status.PASSED
            ),
            Outcome("MCP-SEC-001", "no hidden instructions", "security", Status.FAILED, [poison]),
            Outcome("MCP-SEC-005", "errors do not leak", "security", Status.FAILED, [leak]),
            Outcome("MCP-SEC-004", "canaries", "security", Status.SKIPPED, reason="needs sandbox"),
            Outcome("MCP-ROB-002", "fuzzing", "robustness", Status.ERROR, reason="KeyError: x"),
        ],
        calls={"server/discover": 1, "tools/list": 2},
        tool_calls={"get_weather": 3},
    )
