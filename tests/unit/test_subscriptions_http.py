"""p4-s06: subscriptions/listen over HTTP, where the stream stays open after the acknowledgement."""

import json
import time
from collections.abc import AsyncIterator

import anyio
import httpx
import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.failure import SubscriptionAcknowledged
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session
from mcp_touchstone.transport.http import HttpConnection

pytestmark = pytest.mark.anyio


def handler_for(ack: bool):  # type: ignore[no-untyped-def]
    async def events(rid: object) -> AsyncIterator[bytes]:
        if ack:
            message = {
                "jsonrpc": "2.0",
                "method": "notifications/subscriptions/acknowledged",
                "params": {
                    "_meta": {"io.modelcontextprotocol/subscriptionId": rid},
                    "notifications": {"toolsListChanged": True},
                },
            }
            yield f"data: {json.dumps(message)}\n\n".encode()
        await anyio.sleep(60)  # the subscription stays open

    def handler(request: httpx.Request) -> httpx.Response:
        rid = json.loads(request.content)["id"]
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=events(rid)
        )

    return handler


async def run(ack: bool) -> tuple[Status, float]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler_for(ack)))
    async with HttpConnection("http://x/mcp", client=client) as conn:
        n = Negotiation(
            era=Era.MODERN, version="2026-07-28", capabilities={"tools": {"listChanged": True}}
        )
        context = Context(session=Session(conn, n, timeout=5), inventory=Inventory())
        start = time.monotonic()
        [outcome] = await run_checks(context, [SubscriptionAcknowledged])
        return outcome.status, time.monotonic() - start


async def test_acknowledged_stream_passes_quickly() -> None:
    status, elapsed = await run(ack=True)
    assert status is Status.PASSED
    assert elapsed < 1  # returned on the acknowledgement, not at the timeout


async def test_missing_acknowledgement_is_reported_after_the_wait() -> None:
    status, elapsed = await run(ack=False)
    assert status is Status.FAILED
    assert elapsed >= 2.5


async def test_skipped_without_list_changed() -> None:
    n = Negotiation(era=Era.MODERN, version="2026-07-28", capabilities={"tools": {}})
    from tests.fakes import FakeConnection

    context = Context(
        session=Session(FakeConnection(kind="http"), n, timeout=5), inventory=Inventory()
    )
    [outcome] = await run_checks(context, [SubscriptionAcknowledged])
    assert outcome.status is Status.SKIPPED
