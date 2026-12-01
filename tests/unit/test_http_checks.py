"""p2-s05: the HTTP header checks separate "executed" (always bad) from "rejected differently"."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.transport import (
    MethodHeaderMismatch,
    MissingVersionHeader,
    NameHeaderMismatch,
    NoSessionIds,
    NotificationAccepted,
)
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Exchange, Negotiation, Session
from mcp_touchstone.transport import Reply
from tests.fakes import FakeConnection, err

pytestmark = pytest.mark.anyio


def ctx(
    script: dict[str, Any] | None = None,
    *,
    era: Era = Era.MODERN,
    inventory: Inventory | None = None,
) -> Context:
    conn = FakeConnection(script or {}, kind="http")
    version = "2026-07-28" if era is Era.MODERN else "2025-11-25"
    return Context(
        session=Session(conn, Negotiation(era=era, version=version), timeout=5),
        inventory=inventory or Inventory(),
    )


async def one(context: Context, check: type, after_close: bool = False) -> Any:
    [outcome] = await run_checks(context, [check], after_close=after_close)
    return outcome


def executed() -> Reply:
    return Reply(id=1, result={"capabilities": {}}, http_status=200)


@pytest.mark.parametrize("check", [MethodHeaderMismatch, MissingVersionHeader])
async def test_executing_a_bad_request_is_always_a_finding(check: type) -> None:
    outcome = await one(ctx({"server/discover": executed()}), check)
    assert "executed the request" in outcome.findings[0].message


async def test_strict_check_needs_400_and_32020() -> None:
    outcome = await one(ctx({"server/discover": err(-32600, status=400)}), MethodHeaderMismatch)
    assert "expected HTTP 400 with error -32020" in outcome.findings[0].message


async def test_version_check_accepts_any_rejection() -> None:
    outcome = await one(ctx({"server/discover": err(-32600, status=400)}), MissingVersionHeader)
    assert outcome.status is Status.PASSED


async def test_name_check_is_skipped_without_prompts_or_resources() -> None:
    context = ctx()
    outcome = await one(context, NameHeaderMismatch)
    assert outcome.status is Status.SKIPPED
    assert context.session.conn.calls == {}


async def test_name_check_uses_prompts_get_and_a_wrong_name() -> None:
    context = ctx(
        {"prompts/get": err(-32020, status=400)},
        inventory=Inventory(prompts=[{"name": "forecast"}]),
    )
    outcome = await one(context, NameHeaderMismatch)
    sent = context.session.conn.sent[-1]  # type: ignore[attr-defined]
    assert outcome.status is Status.PASSED
    assert sent.params["name"] == "forecast"
    assert sent.headers["Mcp-Name"] == "mcp-touchstone-other-name"


async def test_session_ids_on_probes_do_not_count() -> None:
    context = ctx()
    minted = Reply(id=1, result={}, http_status=200, http_headers={"Mcp-Session-Id": "x"})
    context.session.history.append(Exchange("server/discover", {}, minted, probe=True))
    assert (await one(context, NoSessionIds, after_close=True)).status is Status.PASSED
    context.session.history.append(Exchange("tools/list", {}, minted))
    assert (await one(context, NoSessionIds, after_close=True)).status is Status.FAILED


async def test_notifications_need_202() -> None:
    context = ctx(era=Era.LEGACY)
    context.session.conn.notify_statuses = [("notifications/initialized", 200)]  # type: ignore[attr-defined]
    outcome = await one(context, NotificationAccepted)
    assert outcome.findings[0].message == (
        "notifications/initialized answered with HTTP 200, expected 202"
    )
