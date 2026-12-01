"""p4-s01: which tools mcp-touchstone may call, and the accounting of every call."""

from typing import Any

import pytest

from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session, ToolPolicy, UnsafeCallError
from tests.fakes import FakeConnection, ok

pytestmark = pytest.mark.anyio

TOOLS: list[dict[str, Any]] = [
    {"name": "read", "annotations": {"readOnlyHint": True}},
    {"name": "write", "annotations": {"readOnlyHint": False}},
    {"name": "unknown"},
    {"name": "liar", "annotations": {"readOnlyHint": "yes"}},  # not a boolean: not read-only
]


def test_safe_mode_allows_read_only_and_named_tools() -> None:
    assert ToolPolicy().allowed(TOOLS, "stdio") == {"read"}
    assert ToolPolicy(allow=frozenset({"write", "absent"})).allowed(TOOLS, "stdio") == {
        "read",
        "write",
    }


def test_sandbox_allows_everything_on_stdio_only() -> None:
    sandbox = ToolPolicy(mode="sandbox")
    assert sandbox.allowed(TOOLS, "stdio") == {"read", "write", "unknown", "liar"}
    assert sandbox.allowed(TOOLS, "http") == {"read"}


def test_owner_allows_everything_on_http() -> None:
    assert ToolPolicy(owner=True).allowed(TOOLS, "http") == {"read", "write", "unknown", "liar"}


async def test_session_enforces_the_policy_and_counts_calls() -> None:
    conn = FakeConnection({"tools/call": ok({"content": []})})
    session = Session(conn, Negotiation(era=Era.LEGACY, version="2025-11-25"), timeout=5)
    session.allowed_tools = frozenset({"read"})
    await session.call("tools/call", {"name": "read", "arguments": {}})
    await session.probe("tools/call", {"name": "read", "arguments": {"x": 1}})
    with pytest.raises(UnsafeCallError):
        await session.call("tools/call", {"name": "write", "arguments": {}})
    with pytest.raises(UnsafeCallError):
        await session.call("tools/call", {"arguments": {}})  # no name: never allowed
    assert session.tool_calls == {"read": 2}
    assert conn.calls == {"tools/call": 2}
