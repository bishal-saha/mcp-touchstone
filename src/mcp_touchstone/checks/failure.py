"""Failure behaviour: what the server does when requests are cancelled, arrive together, return
a lot of data, or open long-lived subscriptions."""

from __future__ import annotations

import time
from typing import Any

import anyio

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.fuzz import example
from mcp_touchstone.protocol import Era
from mcp_touchstone.transport import Reply, RequestTimeout, TransportError
from mcp_touchstone.transport.stdio import StdioConnection

CANCEL_WAIT = 3.0  # how long to wait for an answer after cancelling
CANCEL_GRACE = 1.0  # an answer this soon after the cancel may have been in flight already
CONCURRENT = 8


def callable_tool(ctx: Context) -> dict[str, Any]:
    for tool in ctx.inventory.tools:
        if isinstance(tool, dict) and tool.get("name") in ctx.session.allowed_tools:
            return tool
    raise NotApplicable(
        "no tool may be called: safe mode calls only tools marked readOnlyHint "
        "(use --allow-tool, or --mode sandbox)"
    )


@register
class CancellationHonoured(Check):
    """A cancelled request is not answered.

    On stdio a client cancels a request with ``notifications/cancelled``; the server SHOULD stop
    the work and MUST NOT send a response for it. A server that ignores cancellations keeps
    running work nobody wants (and may be billed for), and its late answer can confuse the client.
    mcp-touchstone starts one allowed tool call, cancels it at once and waits 3 seconds: no answer
    passes; an answer more than a second after the cancel is a finding; a tool that answers faster
    than that cannot be judged and the check is skipped.
    """

    id = "MCP-FAIL-001"
    title = "cancelled requests are not answered"
    suite = "failure"
    severity = Severity.MEDIUM
    spec_ref = "basic/patterns/cancellation"
    transports = frozenset({"stdio"})
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        conn = ctx.session.conn
        if not isinstance(conn, StdioConnection):  # pragma: no cover - transports excludes HTTP
            raise NotApplicable("cancellation over HTTP is closing the stream")
        tool = callable_tool(ctx)
        arguments = example(tool.get("inputSchema"))
        seen: dict[str, Any] = {}
        sent = conn.sent_signal = anyio.Event()

        async def call() -> None:
            try:
                await ctx.session.call(
                    "tools/call",
                    {"name": tool["name"], "arguments": arguments},
                    timeout=CANCEL_WAIT,
                )
                seen["answered_at"] = time.monotonic()
            except RequestTimeout:
                seen["timeout"] = True

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(call)
            with anyio.move_on_after(1.0):
                await sent.wait()
            conn.sent_signal = None
            cancelled_at = time.monotonic()
            await conn.notify(
                "notifications/cancelled",
                {"requestId": conn.last_request_id, "reason": "mcp-touchstone cancellation test"},
            )
        if "timeout" in seen:
            return []
        late = seen["answered_at"] - cancelled_at
        if late <= CANCEL_GRACE:
            raise NotApplicable(
                f"tool {tool['name']!r} answered {late:.2f} s after the cancel, "
                "too fast to tell whether the cancel was honoured"
            )
        return [
            self.finding(
                f"tool {tool['name']!r} answered {late:.1f} s after it was "
                "cancelled; the server did not stop the work"
            )
        ]


@register
class ConcurrentRequests(Check):
    """Requests sent at the same time are all answered, and answered the same.

    Clients pipeline requests: an agent may list tools while another call is running. A server
    SHOULD handle concurrent requests; one that drops, mixes up or serialises them into timeouts
    breaks clients in ways that are hard to reproduce. mcp-touchstone sends 8 identical list
    requests at once and expects 8 identical answers.
    """

    id = "MCP-FAIL-002"
    title = "concurrent requests are all answered"
    suite = "failure"
    severity = Severity.MEDIUM
    spec_ref = "basic/index#requests (servers SHOULD handle concurrent requests)"
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        session = ctx.session
        if "tools" in session.negotiation.capabilities:
            method = "tools/list"
        else:
            method = "server/discover" if session.era is Era.MODERN else "ping"
        replies: list[Reply | str] = []

        async def one() -> None:
            try:
                replies.append(await session.probe(method, timeout=min(session.timeout, 5.0)))
            except RequestTimeout:
                replies.append("timeout")
            except TransportError as exc:
                replies.append(f"failed: {exc}")

        async with anyio.create_task_group() as tasks:
            for _ in range(CONCURRENT):
                tasks.start_soon(one)
        failed = [r for r in replies if not isinstance(r, Reply) or not r.ok]
        if failed:
            reasons = sorted({r if isinstance(r, str) else "an error" for r in failed})
            return [
                self.finding(
                    f"{len(failed)} of {CONCURRENT} concurrent {method} requests "
                    f"were not answered ({', '.join(reasons)})"
                )
            ]
        if method == "tools/list":
            lists = {
                tuple(
                    sorted(
                        str(t.get("name")) for t in r.result.get("tools", []) if isinstance(t, dict)
                    )
                )
                for r in replies
                if isinstance(r, Reply) and isinstance(r.result, dict)
            }
            if len(lists) > 1:
                return [
                    self.finding(
                        f"{CONCURRENT} concurrent tools/list requests got "
                        f"{len(lists)} different tool lists"
                    )
                ]
        return []
