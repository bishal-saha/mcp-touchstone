"""p2-s01: every request is recorded; checks can send unusual probes; after-close checks."""

import sys
from pathlib import Path
from typing import Any

import pytest

from mcp_touchstone import protocol
from mcp_touchstone.checks import Check, Context, Finding, Severity, Status, run_checks
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session, UnsafeCallError
from mcp_touchstone.transport import RequestTimeout
from mcp_touchstone.transport.stdio import StdioConnection
from tests.fakes import FakeConnection, ok

pytestmark = pytest.mark.anyio

MODERN = "2026-07-28"
ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]


def modern_session(script: dict[str, Any], kind: str = "stdio") -> Session:
    conn = FakeConnection(script, kind=kind)  # type: ignore[arg-type]
    return Session(conn, Negotiation(era=Era.MODERN, version=MODERN), timeout=5)


async def test_history_records_calls_and_probes_in_order() -> None:
    session = modern_session({"tools/list": ok({}), "x/y": RequestTimeout("slow")})
    await session.call("tools/list")
    with pytest.raises(RequestTimeout):
        await session.probe("x/y")
    [first, second] = session.history
    assert (first.method, first.probe, first.reply is not None) == ("tools/list", False, True)
    assert (second.method, second.probe, second.reply, second.error) == ("x/y", True, None, "slow")


async def test_probe_can_change_the_version() -> None:
    session = modern_session({"server/discover": ok({})}, kind="http")
    await session.probe("server/discover", version="1999-01-01")
    sent = session.conn.sent[-1]  # type: ignore[attr-defined]
    assert sent.params["_meta"][protocol.META_PROTOCOL_VERSION] == "1999-01-01"
    assert sent.headers["MCP-Protocol-Version"] == "1999-01-01"


async def test_probe_can_drop_meta_and_replace_headers() -> None:
    session = modern_session({"tools/list": ok({})}, kind="http")
    await session.probe("tools/list", meta=None, headers={"Mcp-Method": "prompts/list"})
    sent = session.conn.sent[-1]  # type: ignore[attr-defined]
    assert sent.params is None
    assert sent.headers == {"Mcp-Method": "prompts/list"}


async def test_probe_refuses_tools_call() -> None:
    session = modern_session({})
    with pytest.raises(UnsafeCallError):
        await session.probe("tools/call", {"name": "x"})


class ShutdownSeen(Check):
    id = "MCP-TEST-010"
    title = "records the shutdown"
    suite = "test"
    severity = Severity.INFO
    spec_ref = "x"
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        return [self.finding(str(getattr(ctx.session.conn, "shutdown", None)))]


async def test_after_close_checks_run_only_in_the_after_close_pass() -> None:
    async with StdioConnection(ECHO) as conn:
        session = Session(conn, Negotiation(era=Era.MODERN, version=MODERN), timeout=5)
        ctx = Context(session=session, inventory=Inventory())
        assert await run_checks(ctx, [ShutdownSeen]) == []
    [outcome] = await run_checks(ctx, [ShutdownSeen], after_close=True)
    assert outcome.status is Status.FAILED
    assert outcome.findings[0].message == "eof"


async def test_shutdown_records_kill_for_a_stubborn_server() -> None:
    conn = StdioConnection([*ECHO, "--ignore-eof"], grace_seconds=0.3)
    await conn.start()
    await conn.request("tools/list", timeout=5)
    await conn.aclose()
    assert conn.shutdown == "kill"  # it ignores both stdin EOF and SIGTERM


async def test_shutdown_records_an_early_exit() -> None:
    conn = StdioConnection([*ECHO, "--exit-on", "boom"])
    await conn.start()
    with pytest.raises(Exception):  # noqa: B017 - the request fails because the server exits
        await conn.request("boom", timeout=5)
    await conn.aclose()
    assert conn.shutdown == "exited"


@pytest.mark.parametrize(
    ("shutdown", "failed"), [("eof", False), ("exited", False), ("terminate", True), ("kill", True)]
)
async def test_exits_on_eof_check(shutdown: str, failed: bool) -> None:
    from mcp_touchstone.checks.transport import ExitsOnEof

    conn = FakeConnection()
    conn.shutdown = shutdown  # type: ignore[attr-defined]
    session = Session(conn, Negotiation(era=Era.MODERN, version=MODERN), timeout=5)
    [outcome] = await run_checks(
        Context(session=session, inventory=Inventory()), [ExitsOnEof], after_close=True
    )
    assert (outcome.status is Status.FAILED) is failed
