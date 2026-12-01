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
