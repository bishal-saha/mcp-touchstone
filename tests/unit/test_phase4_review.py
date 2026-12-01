"""p4-s07: fixes from the phase-4 review, one test per finding."""

import json
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.robustness import InputFuzzing
from mcp_touchstone.fuzz import mutations
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.sandbox import _alive
from mcp_touchstone.session import Negotiation, Session
from mcp_touchstone.transport.http import HttpConnection
from mcp_touchstone.transport.stdio import StdioConnection
from tests.fakes import FakeConnection, ok

pytestmark = pytest.mark.anyio

ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]


# 1: orphaned sandbox containers are found by the owner's pid ------------------------------------


def test_alive() -> None:
    import os

    assert _alive(os.getpid())
    assert not _alive(2**22 + 12345)  # beyond the default pid range


# 2: null-id errors stay with the broken message, not the next request -------------------------


async def test_null_id_errors_can_be_kept_out_of_matching() -> None:
    async with StdioConnection([*ECHO, "--null-id-on", "boom"]) as conn:
        conn.match_null_id = False
        with pytest.raises(Exception):  # noqa: B017 - the request times out: its error is a stray
            await conn.request("boom", timeout=0.5)
        assert [m.id for m in conn.stray] == [None]


# 3, 4, 6: fuzz judging and budget ---------------------------------------------------------------


def test_nothing_is_judged_when_the_base_input_is_invalid() -> None:
    schema = {
        "type": "object",
        "$defs": {"C": {"type": "string", "pattern": "^[A-Z]{3}$"}},
        "properties": {"code": {"$ref": "#/$defs/C"}},
        "required": ["code"],
    }
    assert not any(c.judged for c in mutations(schema))


def test_null_is_judged_only_for_required_parameters() -> None:
    schema = {
        "type": "object",
        "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
        "required": ["a"],
    }
    cases = {c.name: c for c in mutations(schema)}
    assert cases["null for 'a'"].judged
    assert not cases["null for 'b'"].judged


def test_the_most_useful_cases_come_first() -> None:
    schema = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
    names = [c.name for c in mutations(schema)][:5]
    assert names == [
        "minimal valid input",
        "missing required 'city'",
        "arguments that are a list, not an object",
        "100,000-character string for 'city'",
        "odd Unicode for 'city'",
    ]


async def test_budget_is_a_hard_cap() -> None:
    tools = [
        {"name": f"t{i}", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}
        for i in range(10)
    ]
    conn = FakeConnection(
        {
            "tools/call": lambda p: ok({"content": [], "isError": True}),
            "tools/list": ok({"tools": []}),
        }
    )
    session = Session(
        conn,
        Negotiation(era=Era.LEGACY, version="2025-11-25", capabilities={"tools": {}}),
        timeout=5,
    )
    session.allowed_tools = frozenset(t["name"] for t in tools)
    ctx = Context(session=session, inventory=Inventory(tools=tools), fuzz_budget=4)
    await run_checks(ctx, [InputFuzzing])
    assert conn.calls["tools/call"] == 4


# 7: a valid input's own output is not scanned for traces ----------------------------------------


async def test_valid_output_quoting_a_trace_is_not_a_finding() -> None:
    log = 'Traceback (most recent call last):\n  File "app.py", line 3'
    tools = [
        {
            "name": "read_log",
            "inputSchema": {"type": "object"},
            "annotations": {"readOnlyHint": True},
        }
    ]
    conn = FakeConnection(
        {
            "tools/call": lambda p: (
                ok({"content": [{"type": "text", "text": log}]})
                if p and p.get("arguments") == {}
                else ok({"content": [], "isError": True})
            ),
            "tools/list": ok({"tools": []}),
        }
    )
    session = Session(
        conn,
        Negotiation(era=Era.LEGACY, version="2025-11-25", capabilities={"tools": {}}),
        timeout=5,
    )
    session.allowed_tools = frozenset({"read_log"})
    [outcome] = await run_checks(
        Context(session=session, inventory=Inventory(tools=tools)), [InputFuzzing]
    )
    assert outcome.status is Status.PASSED, outcome.findings


# 11, 12: stream_events never raises on timeout, and parses a JSON body whole --------------------


async def test_stream_events_timeout_is_not_an_error() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await anyio.sleep(5)
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    async with HttpConnection("http://x/mcp", client=client) as conn:
        start = time.monotonic()
        status, messages = await conn.stream_events(
            "subscriptions/listen", {}, timeout=0.3, until=lambda m: True
        )
    assert (status, messages) == (0, [])
    assert time.monotonic() - start < 2


async def test_stream_events_parses_a_json_refusal() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        rid = json.loads(request.content)["id"]
        error: dict[str, Any] = {"code": -32601, "message": "Method not found"}
        return httpx.Response(404, json={"jsonrpc": "2.0", "id": rid, "error": error})

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    async with HttpConnection("http://x/mcp", client=client) as conn:
        status, messages = await conn.stream_events(
            "subscriptions/listen", {}, timeout=2, until=lambda m: False
        )
    assert status == 404
    assert [m.kind for m in messages] == ["error"]
