"""p1-s11: a server that tries to crash, hang, flood or fool mcp-touchstone must fail to."""

import io
import json
import os
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path

import anyio
import httpx
import pytest
from rich.console import Console

from mcp_touchstone import jsonrpc
from mcp_touchstone.checks import Outcome, Severity, Status
from mcp_touchstone.protocol import Era
from mcp_touchstone.report.terminal import render_terminal, safe_text
from mcp_touchstone.session import Negotiation, Session, UnsafeCallError, negotiate
from mcp_touchstone.transport import MAX_RECORDED, RequestTimeout, TransportError
from mcp_touchstone.transport.http import HttpConnection
from mcp_touchstone.transport.stdio import StdioConnection
from tests.fakes import FakeConnection
from tests.unit.test_report import report

pytestmark = pytest.mark.anyio

ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]
URL = "http://server.test/mcp"


# -- parsing and encoding --------------------------------------------------------------------------


def test_nesting_limit_ignores_brackets_inside_strings() -> None:
    text = "[" * (jsonrpc.MAX_NESTING + 10)
    line = '{"jsonrpc": "2.0", "id": 1, "result": {"text": "' + text + '"}}'
    assert jsonrpc.parse_line(line).kind != "invalid"


def test_nesting_just_under_the_limit_still_parses() -> None:
    depth = jsonrpc.MAX_NESTING - 2
    line = '{"jsonrpc": "2.0", "id": 1, "result": {"v": ' + "[" * depth + "]" * depth + "}}"
    assert jsonrpc.parse_line(line).kind != "invalid"


def test_deeply_nested_json_is_invalid_not_a_crash() -> None:
    message = jsonrpc.parse_line("[" * 100_000)
    assert message.kind == "invalid"
    assert message.problem == "nested too deeply"


def test_lone_surrogate_from_a_server_can_be_sent_back() -> None:
    cursor = jsonrpc.parse_line('{"jsonrpc":"2.0","id":1,"result":{"c":"\\ud800"}}').payload
    assert cursor is not None
    data = jsonrpc.encode(jsonrpc.request(2, "tools/list", {"cursor": cursor["result"]["c"]}))
    assert data.endswith(b"\n")
    assert json.loads(data)["params"]["cursor"] == "\ud800"


# -- stdio -----------------------------------------------------------------------------------------


async def test_hostile_line_does_not_kill_the_reader() -> None:
    async with StdioConnection([*ECHO, "--deep"]) as conn:
        reply = await conn.request("tools/list", timeout=5)
        assert reply.ok
        assert conn.stdout_noise[0].problem == "nested too deeply"


async def test_null_id_error_answers_the_only_pending_request() -> None:
    async with StdioConnection([*ECHO, "--null-id-on", "server/discover"]) as conn:
        start = time.monotonic()
        reply = await conn.request("server/discover", timeout=5)
        assert time.monotonic() - start < 2
    assert reply.error == {"code": -32600, "message": "bad"}


async def test_children_are_killed_when_the_leader_has_exited(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    async with StdioConnection([*ECHO, "--child-pidfile", str(pidfile)], grace_seconds=1) as conn:
        await conn.request("tools/list", timeout=5)
    child = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        await anyio.sleep(0.1)
    os.kill(child, 9)
    pytest.fail("the server's child process survived shutdown")


async def test_blocked_stdin_write_times_out() -> None:
    async with StdioConnection([*ECHO, "--no-read"], grace_seconds=0.5) as conn:
        start = time.monotonic()
        with pytest.raises(RequestTimeout):
            await conn.request("tools/list", {"blob": "x" * 2_000_000}, timeout=0.5)
        assert time.monotonic() - start < 2


async def test_noise_flood_is_capped() -> None:
    async with StdioConnection([*ECHO, "--flood", str(MAX_RECORDED + 500)]) as conn:
        await conn.request("tools/list", timeout=10)
        assert len(conn.stdout_noise) == MAX_RECORDED
        assert conn.dropped["stdout_noise"] == 500


# -- HTTP ------------------------------------------------------------------------------------------


def body_id(request: httpx.Request) -> object:
    return json.loads(request.content)["id"]


async def test_sse_stream_left_open_returns_on_the_final_message() -> None:
    async def events(rid: object) -> AsyncIterator[bytes]:
        final = {"jsonrpc": "2.0", "id": rid, "result": {"ok": True}}
        yield f"data: {json.dumps(final)}\n\n".encode()
        await anyio.sleep(60)  # never closes

    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"content-type": "text/event-stream"}
        return httpx.Response(200, headers=headers, content=events(body_id(request)))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection(URL, client=client) as conn:
        start = time.monotonic()
        reply = await conn.request("tools/list", timeout=5)
        assert time.monotonic() - start < 1
    assert reply.result == {"ok": True}


async def test_oversized_body_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_touchstone.transport import http

    monkeypatch.setattr(http, "MAX_BODY_CHARS", 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="x" * 5000)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection(URL, client=client) as conn:
        with pytest.raises(TransportError, match="larger than"):
            await conn.request("tools/list", timeout=5)


async def test_deep_json_over_http_is_recorded() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="[" * 100_000))
    )
    async with HttpConnection(URL, client=client) as conn:
        reply = await conn.request("tools/list", timeout=5)
        assert reply.result is None
        assert conn.invalid_messages[0].problem == "nested too deeply"


async def test_legacy_delete_carries_protocol_version() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "DELETE":
            return httpx.Response(200)
        if "id" not in json.loads(request.content):  # notifications/initialized
            return httpx.Response(202)
        rid = body_id(request)
        result = {"protocolVersion": "2025-11-25", "capabilities": {}}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": rid, "result": result},
            headers={"Mcp-Session-Id": "s1"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection(URL, client=client) as conn:
        await negotiate(conn, profile="legacy")
    assert seen[-1].method == "DELETE"
    assert seen[-1].headers["mcp-protocol-version"] == "2025-11-25"


@pytest.mark.parametrize(
    ("status", "error", "era"),
    [
        (400, {"code": -32022, "message": "no", "data": {"supported": ["2025-11-25"]}}, Era.LEGACY),
        (400, None, Era.LEGACY),
        (404, None, Era.LEGACY),
    ],
)
async def test_negotiation_over_a_real_http_connection(
    status: int, error: dict[str, object] | None, era: Era
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        if message["method"] == "server/discover":
            if error is None:
                return httpx.Response(status)
            payload = {"jsonrpc": "2.0", "id": message["id"], "error": error}
            return httpx.Response(status, json=payload)
        if message["method"] == "initialize":
            result = {"protocolVersion": "2025-11-25", "capabilities": {}}
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": message["id"], "result": result}
            )
        return httpx.Response(202)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection(URL, client=client) as conn:
        session = await negotiate(conn)
    assert session.negotiation.era is era


# -- safety ----------------------------------------------------------------------------------------


async def test_tools_call_is_refused_in_phase_1() -> None:
    negotiation = Negotiation(era=Era.LEGACY, version="2025-11-25")
    session = Session(FakeConnection(), negotiation, timeout=5)
    with pytest.raises(UnsafeCallError):
        await session.call("tools/call", {"name": "delete_everything"})
    assert session.conn.calls["tools/call"] == 0


# -- report ----------------------------------------------------------------------------------------


def render(r: object) -> str:
    console = Console(file=io.StringIO(), width=100, no_color=True, record=True)
    render_terminal(r, console)  # type: ignore[arg-type]
    return console.export_text()


def test_escape_codes_in_version_and_capabilities_are_removed() -> None:
    r = report()
    r.negotiation.version = "2025-11-25\x1b[2J"
    r.negotiation.capabilities = {"tools\x1b[31m": {}}
    text = render(r)
    assert "\x1b" not in text


def test_surrogates_and_bidi_overrides_in_tool_names_are_neutralised() -> None:
    r = report()
    r.inventory.tools = [{"name": "safe\u202eexe.tool", "description": "\ud800 broken"}]
    text = render(r)
    assert "‮" not in text
    assert "\ud800" not in text


def test_safe_text_handles_unicode_tricks() -> None:
    assert safe_text("a\u2028b\u2066c") == "a\ufffdb\ufffdc"
    assert safe_text("x\ud800y") == "x?y"


def test_a_crashed_check_is_not_a_pass() -> None:
    r = report(Outcome("MCP-TEST-003", "crashes", "test", Status.ERROR, reason="KeyError: x"))
    assert r.exit_code(Severity.CRITICAL) == 1


async def test_modern_http_session_ignores_session_ids() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        rid = body_id(request)
        result = {
            "resultType": "complete",
            "ttlMs": 0,
            "cacheScope": "public",
            "supportedVersions": ["2026-07-28"],
            "capabilities": {},
            "tools": [],
        }
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": rid, "result": result},
            headers={"Mcp-Session-Id": "should-be-ignored"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection(URL, client=client) as conn:
        session = await negotiate(conn)
        await session.call("tools/list")
    assert "mcp-session-id" not in seen[-1].headers
    assert all(r.method != "DELETE" for r in seen)
