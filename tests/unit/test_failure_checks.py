"""p4-s05: concurrency judgement (cancellation is covered end to end by the proving ground)."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.failure import CancellationHonoured, ConcurrentRequests
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session
from mcp_touchstone.transport import RequestTimeout
from tests.fakes import FakeConnection, ok

pytestmark = pytest.mark.anyio


def ctx(script: dict[str, Any], capabilities: dict[str, Any]) -> Context:
    n = Negotiation(era=Era.MODERN, version="2026-07-28", capabilities=capabilities)
    return Context(session=Session(FakeConnection(script), n, timeout=5), inventory=Inventory())


async def test_all_answered_and_equal_passes() -> None:
    answers = [ok({"tools": [{"name": "a"}]}) for _ in range(8)]
    [outcome] = await run_checks(ctx({"tools/list": answers}, {"tools": {}}), [ConcurrentRequests])
    assert outcome.status is Status.PASSED


async def test_dropped_requests_are_reported() -> None:
    answers: list[Any] = [ok({"tools": []})] * 5 + [RequestTimeout("slow")] * 3
    [outcome] = await run_checks(ctx({"tools/list": answers}, {"tools": {}}), [ConcurrentRequests])
    assert outcome.findings[0].message.startswith("3 of 8 concurrent tools/list requests")


async def test_different_answers_are_reported() -> None:
    answers = [ok({"tools": [{"name": "a"}]})] * 7 + [ok({"tools": [{"name": "b"}]})]
    [outcome] = await run_checks(ctx({"tools/list": answers}, {"tools": {}}), [ConcurrentRequests])
    assert "2 different tool lists" in outcome.findings[0].message


async def test_without_tools_discover_is_used() -> None:
    context = ctx({"server/discover": [ok({}) for _ in range(8)]}, {})
    [outcome] = await run_checks(context, [ConcurrentRequests])
    assert outcome.status is Status.PASSED
    assert context.session.conn.calls == {"server/discover": 8}


async def test_cancellation_needs_a_callable_tool() -> None:
    context = ctx({}, {"tools": {}})
    from mcp_touchstone.transport.stdio import StdioConnection  # noqa: F401 - type in check

    context.session.conn.kind = "stdio"
    [outcome] = await run_checks(context, [CancellationHonoured])
    assert outcome.status is Status.SKIPPED


# p7-s04 (from the ecosystem scan): a slow tool is not a hung tool.
async def test_rob_002_slow_valid_input_is_low_and_input_specific_hang_is_high() -> None:
    from mcp_touchstone.checks import REGISTRY, Context, Severity, all_checks, run_checks
    from mcp_touchstone.inventory import Inventory
    from mcp_touchstone.protocol import Era
    from mcp_touchstone.session import Negotiation, Session
    from mcp_touchstone.transport import RequestTimeout
    from tests.fakes import FakeConnection, ok

    all_checks()
    tool = {
        "name": "t",
        "inputSchema": {
            "type": "object",
            "properties": {"s": {"type": "string"}},
            "required": ["s"],
        },
    }

    def session_for(answer: object) -> Context:
        conn = FakeConnection({"tools/call": answer, "tools/list": ok({"tools": [tool]})})
        n = Negotiation(era=Era.MODERN, version="2026-07-28", capabilities={"tools": {}})
        session = Session(conn, n, timeout=5)
        session.allowed_tools = frozenset({"t"})
        return Context(session=session, inventory=Inventory(tools=[tool]))

    # Hung on every input (the review's case): a long second wait gets nothing either → medium.
    hung_everywhere = session_for(RequestTimeout("never"))
    (result,) = await run_checks(hung_everywhere, [REGISTRY["MCP-ROB-002"]], after_close=False)
    assert [f.severity for f in result.findings] == [Severity.MEDIUM]
    assert "hung, or extremely slow" in result.findings[0].message

    # Slow by design: the first short wait times out, the long one is answered → low.
    slow = session_for([RequestTimeout("slow"), ok({"content": []})])
    (result,) = await run_checks(slow, [REGISTRY["MCP-ROB-002"]], after_close=False)
    assert [f.severity for f in result.findings] == [Severity.LOW]
    assert "a slow tool" in result.findings[0].message

    def picky(params: dict | None) -> object:  # answers everything but odd Unicode
        args = (params or {}).get("arguments")
        if isinstance(args, dict) and "\ud800" in str(args.get("s", "")):
            return RequestTimeout("never answered")
        return ok({"content": [], "isError": True})

    hung = session_for(picky)
    (result,) = await run_checks(hung, [REGISTRY["MCP-ROB-002"]], after_close=False)
    assert any(
        f.severity is Severity.HIGH
        and "odd Unicode" in f.message
        and "answered other input" in f.message
        for f in result.findings
    )
