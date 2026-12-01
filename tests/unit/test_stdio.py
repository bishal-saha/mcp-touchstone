import sys
import time
from pathlib import Path

import pytest

from mcp_touchstone.transport import RequestTimeout, TransportError
from mcp_touchstone.transport.stdio import StdioConnection

pytestmark = pytest.mark.anyio

ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]


async def test_round_trip() -> None:
    async with StdioConnection(ECHO) as conn:
        reply = await conn.request("tools/list", timeout=5)
    assert reply.ok
    assert reply.result["tools"][0]["name"] == "get_weather"
    assert reply.error is None
    assert reply.elapsed >= 0


async def test_error_reply() -> None:
    async with StdioConnection([*ECHO, "--legacy"]) as conn:
        reply = await conn.request("server/discover", timeout=5)
    assert not reply.ok
    assert reply.error == {"code": -32601, "message": "Method not found"}


async def test_request_times_out() -> None:
    async with StdioConnection([*ECHO, "--silent-on", "tools/list"]) as conn:
        start = time.monotonic()
        with pytest.raises(RequestTimeout):
            await conn.request("tools/list", timeout=0.3)
        assert time.monotonic() - start < 1


async def test_noise_is_recorded_and_requests_still_work() -> None:
    async with StdioConnection([*ECHO, "--noise"]) as conn:
        reply = await conn.request("tools/list", timeout=5)
        assert reply.ok
        assert [m.raw for m in conn.stdout_noise] == ["echo server starting up"]
        assert conn.stdout_noise[0].problem == "not JSON"


async def test_unknown_id_goes_to_stray() -> None:
    async with StdioConnection([*ECHO, "--stray"]) as conn:
        await conn.request("tools/list", timeout=5)
        assert [m.id for m in conn.stray] == [999]


async def test_server_request_is_answered_with_method_not_found() -> None:
    async with StdioConnection([*ECHO, "--server-request"]) as conn:
        await conn.request("tools/list", timeout=5)
        await conn.request("other", timeout=5)  # gives the server time to report our answer
        assert [m.method for m in conn.server_requests] == ["roots/list"]
        got = [n for n in conn.notifications if n.method == "test/got-response"]
        assert got[0].payload is not None
        assert got[0].payload["params"]["error"]["code"] == -32601


async def test_notifications_during_a_request_are_attached_to_its_reply() -> None:
    async with StdioConnection([*ECHO, "--progress"]) as conn:
        first = await conn.request("tools/list", timeout=5)
        second = await conn.request("other", timeout=5)
    assert [n.method for n in first.notifications] == ["notifications/progress"]
    assert [n.method for n in second.notifications] == ["notifications/progress"]


async def test_server_exit_fails_pending_request_without_hanging() -> None:
    async with StdioConnection([*ECHO, "--exit-on", "boom"]) as conn:
        with pytest.raises(TransportError) as info:
            await conn.request("boom", timeout=5)
        assert not isinstance(info.value, RequestTimeout)
    assert conn.returncode == 3


async def test_request_after_exit_fails_fast() -> None:
    async with StdioConnection([*ECHO, "--exit-on", "boom"]) as conn:
        with pytest.raises(TransportError):
            await conn.request("boom", timeout=5)
        with pytest.raises(TransportError):
            await conn.request("tools/list", timeout=5)


async def test_shutdown_kills_stubborn_server() -> None:
    conn = StdioConnection([*ECHO, "--ignore-eof"], grace_seconds=0.5)
    await conn.start()
    await conn.request("tools/list", timeout=5)
    start = time.monotonic()
    await conn.aclose()
    assert time.monotonic() - start < 5
    assert conn.returncode is not None


async def test_stderr_tail_is_bounded() -> None:
    async with StdioConnection([*ECHO, "--stderr-bytes", "200000"], stderr_limit=1000) as conn:
        await conn.request("tools/list", timeout=5)
    assert len(conn.stderr_tail) == 1000


async def test_calls_are_counted() -> None:
    async with StdioConnection(ECHO) as conn:
        await conn.request("tools/list", timeout=5)
        await conn.request("tools/list", timeout=5)
        await conn.notify("notifications/initialized")
    assert conn.calls == {"tools/list": 2, "notifications/initialized": 1}


async def test_missing_command_raises_transport_error() -> None:
    with pytest.raises(TransportError):
        async with StdioConnection(["definitely-not-a-real-command-xyz"]):
            pass
