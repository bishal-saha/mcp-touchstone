import json
from collections.abc import Callable

import httpx
import pytest

from mcp_touchstone.transport import RequestTimeout, TransportError
from mcp_touchstone.transport.http import HttpConnection, parse_sse

pytestmark = pytest.mark.anyio

URL = "http://server.test/mcp"
Handler = Callable[[httpx.Request], httpx.Response]


def connection(handler: Handler) -> HttpConnection:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpConnection(URL, client=client)


def body(request: httpx.Request) -> dict[str, object]:
    data = json.loads(request.content)
    assert isinstance(data, dict)
    return data


def result_for(request: httpx.Request, result: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": body(request)["id"], "result": result})


def test_parse_sse_events() -> None:
    text = (
        ": a comment\r\n"
        "event: message\r\n"
        'data: {"a":1}\r\n'
        "\r\n"
        "data: line one\n"
        "data: line two\n"
        "id: 7\n"
        "\n"
        "data: no blank line at the end"
    )
    assert parse_sse(text) == ['{"a":1}', "line one\nline two", "no blank line at the end"]


async def test_json_response_and_required_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return result_for(request, {"tools": []})

    async with connection(handler) as conn:
        reply = await conn.request("tools/list", timeout=5, headers={"Mcp-Method": "tools/list"})
    assert reply.ok
    assert reply.result == {"tools": []}
    assert reply.http_status == 200
    request = seen[0]
    assert request.method == "POST"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept"] == "application/json, text/event-stream"
    assert request.headers["mcp-method"] == "tools/list"
    assert body(request)["method"] == "tools/list"


async def test_sse_response_with_progress_before_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        rid = body(request)["id"]
        progress = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {"p": 1}}
        final = {"jsonrpc": "2.0", "id": rid, "result": {"done": True}}
        text = f"data: {json.dumps(progress)}\n\ndata: {json.dumps(final)}\n\n"
        return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})

    async with connection(handler) as conn:
        reply = await conn.request("tools/call", timeout=5)
    assert reply.result == {"done": True}
    assert [n.method for n in reply.notifications] == ["notifications/progress"]


async def test_400_with_modern_error_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        error = {"code": -32022, "message": "Unsupported", "data": {"supported": ["2026-07-28"]}}
        return httpx.Response(
            400, json={"jsonrpc": "2.0", "id": body(request)["id"], "error": error}
        )

    async with connection(handler) as conn:
        reply = await conn.request("server/discover", timeout=5)
    assert reply.http_status == 400
    assert reply.error["code"] == -32022
    assert not reply.ok


async def test_error_without_id_is_still_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        error = {"code": -32020, "message": "Header mismatch"}
        return httpx.Response(400, json={"jsonrpc": "2.0", "id": None, "error": error})

    async with connection(handler) as conn:
        reply = await conn.request("tools/list", timeout=5)
    assert reply.error["code"] == -32020


async def test_400_with_empty_body() -> None:
    async with connection(lambda request: httpx.Response(400)) as conn:
        reply = await conn.request("server/discover", timeout=5)
    assert reply.http_status == 400
    assert reply.error is None
    assert reply.result is None


async def test_404_method_not_found_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        error = {"code": -32601, "message": "Method not found"}
        return httpx.Response(
            404, json={"jsonrpc": "2.0", "id": body(request)["id"], "error": error}
        )

    async with connection(handler) as conn:
        reply = await conn.request("nope", timeout=5)
    assert (reply.http_status, reply.error["code"]) == (404, -32601)


async def test_non_json_body_is_recorded() -> None:
    async with connection(lambda request: httpx.Response(200, text="<html>hi</html>")) as conn:
        reply = await conn.request("tools/list", timeout=5)
        assert reply.result is None
        assert reply.raw == "<html>hi</html>"
        assert [m.problem for m in conn.invalid_messages] == ["not JSON"]


async def test_session_id_is_captured_and_sent_back() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "DELETE":
            return httpx.Response(200)
        response = result_for(request, {})
        if body(request)["method"] == "initialize":
            response.headers["Mcp-Session-Id"] = "abc123"
        return response

    async with connection(handler) as conn:
        await conn.request("initialize", timeout=5)
        await conn.request("tools/list", timeout=5)
        assert conn.session_id == "abc123"
    assert "mcp-session-id" not in seen[0].headers
    assert seen[1].headers["mcp-session-id"] == "abc123"
    assert seen[2].method == "DELETE"  # the legacy session is ended on close


async def test_notify_expects_202() -> None:
    async with connection(lambda request: httpx.Response(202)) as conn:
        await conn.notify("notifications/initialized")
        assert conn.notify_statuses == [("notifications/initialized", 202)]
        assert conn.calls == {"notifications/initialized": 1}


async def test_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with connection(handler) as conn:
        with pytest.raises(RequestTimeout):
            await conn.request("tools/list", timeout=0.2)


async def test_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with connection(handler) as conn:
        with pytest.raises(TransportError):
            await conn.request("tools/list", timeout=5)


async def test_calls_are_counted() -> None:
    async with connection(lambda request: result_for(request, {})) as conn:
        await conn.request("tools/list", timeout=5)
        await conn.request("prompts/list", timeout=5)
    assert conn.calls == {"tools/list": 1, "prompts/list": 1}
