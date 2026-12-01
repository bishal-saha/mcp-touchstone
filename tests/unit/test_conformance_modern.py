"""p2-s02: edge cases of the modern-result checks that the proving ground does not reach."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.conformance import (
    CacheHints,
    DeterministicToolOrder,
    ErrorObjects,
    ResultTypePresent,
    UnsupportedVersionError,
)
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Exchange, Negotiation, Session
from mcp_touchstone.transport import Reply
from tests.fakes import FakeConnection, err, ok

pytestmark = pytest.mark.anyio


def ctx(
    script: dict[str, Any] | None = None,
    *,
    era: Era = Era.MODERN,
    kind: str = "stdio",
    capabilities: dict[str, Any] | None = None,
) -> Context:
    conn = FakeConnection(script or {}, kind=kind)  # type: ignore[arg-type]
    version = "2026-07-28" if era is Era.MODERN else "2025-11-25"
    negotiation = Negotiation(era=era, version=version, capabilities=capabilities or {})
    return Context(session=Session(conn, negotiation, timeout=5), inventory=Inventory())


def page(scope: str, cursor: str | None = None) -> Exchange:
    result = {"tools": [], "resultType": "complete", "ttlMs": 0, "cacheScope": scope}
    params = {"cursor": cursor} if cursor else {}
    return Exchange("tools/list", params, ok(result))


async def run_one(context: Context, check: type, after_close: bool = False) -> Any:
    [outcome] = await run_checks(context, [check], after_close=after_close)
    return outcome


async def test_version_error_over_http_needs_status_400() -> None:
    data = {"supported": ["2026-07-28"], "requested": "1999-01-01"}
    reply = err(-32022, "Unsupported", data, status=200)
    outcome = await run_one(ctx({"server/discover": reply}, kind="http"), UnsupportedVersionError)
    assert [f.message for f in outcome.findings] == ["HTTP status was 200, expected 400"]


async def test_version_error_must_echo_requested() -> None:
    reply = err(-32022, "Unsupported", {"supported": ["2026-07-28"]})
    outcome = await run_one(ctx({"server/discover": reply}), UnsupportedVersionError)
    assert "data.requested" in outcome.findings[0].message


async def test_cache_scope_must_match_across_pages() -> None:
    context = ctx()
    context.session.history += [page("public"), page("private", cursor="p2")]
    outcome = await run_one(context, CacheHints, after_close=True)
    assert [f.message for f in outcome.findings] == [
        "tools/list: pages of one list use different cacheScope values"
    ]


async def test_separate_list_requests_may_differ_in_scope() -> None:
    context = ctx()
    context.session.history += [page("public"), page("private")]
    outcome = await run_one(context, CacheHints, after_close=True)
    assert outcome.status is Status.PASSED


async def test_input_required_results_need_no_cache_hints() -> None:
    context = ctx()
    context.session.history.append(Exchange("tools/list", {}, ok({"resultType": "input_required"})))
    outcome = await run_one(context, CacheHints, after_close=True)
    assert outcome.status is Status.PASSED


async def test_result_type_counts_each_method_once() -> None:
    context = ctx()
    context.session.history += [Exchange("tools/list", {}, ok({}))] * 3
    outcome = await run_one(context, ResultTypePresent, after_close=True)
    assert [f.message for f in outcome.findings] == ["tools/list result has no resultType (3x)"]


@pytest.mark.parametrize(
    ("era", "code", "expected"),
    [
        (Era.MODERN, -32050, "MCP-reserved range"),
        (Era.MODERN, -32002, "retired"),
        (Era.LEGACY, -32002, None),  # legacy servers may still use -32002
        (Era.MODERN, -32021, None),
        (Era.MODERN, -32601, None),
    ],
)
async def test_error_code_ranges(era: Era, code: int, expected: str | None) -> None:
    context = ctx(era=era)
    context.session.history.append(Exchange("resources/read", {}, err(code)))
    outcome = await run_one(context, ErrorObjects, after_close=True)
    if expected is None:
        assert outcome.status is Status.PASSED
    else:
        assert expected in outcome.findings[0].message


async def test_error_shape() -> None:
    context = ctx(era=Era.LEGACY)
    context.session.history.append(
        Exchange("x", {}, Reply(id=1, error={"code": "1", "message": None}))
    )
    outcome = await run_one(context, ErrorObjects, after_close=True)
    assert len(outcome.findings) == 2


async def test_tool_order_skipped_without_tools_capability() -> None:
    outcome = await run_one(ctx(), DeterministicToolOrder)
    assert outcome.status is Status.SKIPPED
    assert outcome.reason == "the server has no tools"
