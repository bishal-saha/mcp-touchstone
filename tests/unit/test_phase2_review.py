"""p2-s09: fixes from the phase-2 review, one test per finding."""

import io
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from rich.console import Console

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.conformance import CacheHints, ErrorObjects, ResultTypePresent
from mcp_touchstone.checks.transport import GetRefused, NoSessionIds
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.official import _run_process, run_official
from mcp_touchstone.protocol import Era
from mcp_touchstone.report.terminal import render_terminal
from mcp_touchstone.session import Exchange, Negotiation, Session, negotiate
from mcp_touchstone.transport.http import HttpConnection
from tests.fakes import FakeConnection, err, ok
from tests.unit.test_report import report

pytestmark = pytest.mark.anyio


def ctx(**negotiation: Any) -> Context:
    n = Negotiation(era=Era.MODERN, version="2026-07-28", **negotiation)
    return Context(
        session=Session(FakeConnection(kind="http"), n, timeout=5), inventory=Inventory()
    )


async def one(context: Context, check: type, after_close: bool = False) -> Any:
    [outcome] = await run_checks(context, [check], after_close=after_close)
    return outcome


# 1: the official suite's whole process group dies on timeout -----------------------------------


async def test_official_timeout_kills_the_process_group(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    script = (
        "import subprocess, sys, time; "
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        f"open({str(pidfile)!r}, 'w').write(str(c.pid)); time.sleep(60)"
    )
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        await _run_process([sys.executable, "-c", script], 1.0)
    assert time.monotonic() - start < 5
    child = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        await anyio.sleep(0.1)
    os.kill(child, 9)
    pytest.fail("the official suite's child process survived the timeout")


async def test_official_timeout_keeps_partial_results() -> None:
    async def runner(command: list[str], timeout: float) -> tuple[int, str]:
        out = Path(command[command.index("-o") + 1]) / "server-tools-list-2026-12-01T06-21-35-172Z"
        out.mkdir(parents=True)
        (out / "checks.json").write_text(json.dumps([{"id": "tools-list", "status": "SUCCESS"}]))
        raise TimeoutError

    outcomes = await run_official("http://x/mcp", version="2026-07-28", runner=runner)
    assert [o.status for o in outcomes] == [Status.PASSED, Status.ERROR]


async def test_official_package_cannot_be_an_option() -> None:
    [outcome] = await run_official("http://x/mcp", version="2026-07-28", package="--registry=x")
    assert "not an npm package name" in outcome.reason


# 2: the report does not claim "no tools were called" when the official suite ran ---------------


def test_report_says_the_official_suite_called_tools() -> None:
    r = report()
    r.official_ran = True
    console = Console(file=io.StringIO(), width=200, no_color=True, record=True)
    render_terminal(r, console)
    text = console.export_text()
    assert "The official suite also ran and called the server's tools" in text
    assert "everything server" in text


# 3: GET check skips servers that also support 2025-11-25 ---------------------------------------


async def test_get_check_skips_dual_era_servers() -> None:
    context = ctx(discover_result={"supportedVersions": ["2026-07-28", "2025-11-25"]})
    outcome = await one(context, GetRefused)
    assert outcome.status is Status.SKIPPED


# 4: the discover reply is in the history ---------------------------------------------------------


async def test_session_id_minted_only_on_discover_is_caught() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        result = {
            "resultType": "complete",
            "ttlMs": 0,
            "cacheScope": "public",
            "supportedVersions": ["2026-07-28"],
            "capabilities": {},
        }
        headers = {"Mcp-Session-Id": "only-here"} if message["method"] == "server/discover" else {}
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": message["id"], "result": result}, headers=headers
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with HttpConnection("http://x/mcp", client=client) as conn:
        session = await negotiate(conn)
    assert [e.method for e in session.history] == ["server/discover"]
    context = Context(session=session, inventory=Inventory())
    assert (await one(context, NoSessionIds, after_close=True)).status is Status.FAILED


# 5, 8, 9: cache hints on resources/read, resultType values, retired codes -----------------------


async def test_resources_read_needs_cache_hints() -> None:
    context = ctx()
    read = ok({"resultType": "complete", "contents": []})
    context.session.history.append(Exchange("resources/read", {"uri": "x"}, read))
    outcome = await one(context, CacheHints, after_close=True)
    assert {f.message.split(":")[0] for f in outcome.findings} == {"resources/read"}


async def test_unknown_result_type_is_reported() -> None:
    context = ctx()
    context.session.history.append(Exchange("tools/list", {}, ok({"resultType": "maybe"})))
    outcome = await one(context, ResultTypePresent, after_close=True)
    assert '"complete" or "input_required"' in outcome.findings[0].message


async def test_retired_code_is_reported_once() -> None:
    context = ctx()
    context.session.history.append(Exchange("x", {}, err(-32042)))
    outcome = await one(context, ErrorObjects, after_close=True)
    assert len(outcome.findings) == 1
    assert "retired" in outcome.findings[0].message
