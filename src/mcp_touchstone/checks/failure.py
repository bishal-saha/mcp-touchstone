"""Failure behaviour: what the server does when requests are cancelled, arrive together, return
a lot of data, or open long-lived subscriptions."""

from __future__ import annotations

import time
from typing import Any

import anyio

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.fuzz import example
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import UnsafeCallError
from mcp_touchstone.transport import Reply, RequestTimeout, TransportError
from mcp_touchstone.transport.http import HttpConnection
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
                    timeout=CANCEL_WAIT + CANCEL_GRACE + 1.0,  # the wait counts from the cancel
                )
                seen["answered_at"] = time.monotonic()
            except TransportError as exc:  # includes the server dying mid-call
                if isinstance(exc, RequestTimeout):
                    seen["timeout"] = True
                else:
                    seen["error"] = str(exc)
            except UnsafeCallError as exc:
                seen["error"] = str(exc)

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
        if "error" in seen:
            raise NotApplicable(f"the call to cancel failed: {seen['error']}")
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
                # Generous: a server that answers one at a time is allowed, only drops are not.
                replies.append(await session.probe(method, timeout=min(session.timeout * 2, 30)))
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


LARGE_REPLY = 4 * 1024 * 1024
LISTEN_WAIT = 3.0
SUBSCRIPTION_ID = "io.modelcontextprotocol/subscriptionId"
ACKNOWLEDGED = "notifications/subscriptions/acknowledged"


@register
class BoundedResults(Check):
    """Results stay a reasonable size.

    A client keeps every result in memory and often passes it to a model, whose context is
    limited. Large lists should be paginated and large content split or summarised. mcp-touchstone
    reads the first listed resource and then looks at every reply of the run so far: one over
    4 MiB is reported.
    """

    id = "MCP-FAIL-003"
    title = "results are bounded"
    suite = "failure"
    severity = Severity.MEDIUM
    spec_ref = "server/utilities/pagination; design §5.2.4 (heuristic 4 MiB threshold)"
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        resources = [r for r in ctx.inventory.resources if isinstance(r.get("uri"), str)]
        if resources:
            try:
                await ctx.session.probe("resources/read", {"uri": resources[0]["uri"]})
            except TransportError:
                pass  # a failure here is another check's business; the sizes still count
        big = sorted(
            (
                (e.reply.size, e.method)
                for e in ctx.session.history
                if e.reply is not None and e.reply.size > LARGE_REPLY
            ),
            reverse=True,
        )
        return [
            self.finding(f"a {method} reply was {size / 1024 / 1024:.1f} MiB")
            for size, method in big[:3]
        ]


def _filter(capabilities: dict[str, Any], resources: list[dict[str, Any]]) -> dict[str, Any]:
    """The subscriptions/listen filter matching what the server declares it can notify."""
    wanted: dict[str, Any] = {}
    for capability, field in (
        ("tools", "toolsListChanged"),
        ("prompts", "promptsListChanged"),
        ("resources", "resourcesListChanged"),
    ):
        declared = capabilities.get(capability)
        if isinstance(declared, dict) and declared.get("listChanged") is True:
            wanted[field] = True
    declared = capabilities.get("resources")
    uris = [r["uri"] for r in resources if isinstance(r.get("uri"), str)]
    if isinstance(declared, dict) and declared.get("subscribe") is True and uris:
        wanted["resourceSubscriptions"] = uris[:1]
    return wanted


def _subscription_of(message: Any) -> Any:
    params = message.payload.get("params") if message.payload else None
    meta = params.get("_meta") if isinstance(params, dict) else None
    return meta.get(SUBSCRIPTION_ID) if isinstance(meta, dict) else None


@register
class SubscriptionAcknowledged(Check):
    """``subscriptions/listen`` is acknowledged first, with the subscription's id.

    A 2026-07-28 server that declares ``listChanged`` (or resource ``subscribe``) must accept
    ``subscriptions/listen`` and MUST send ``notifications/subscriptions/acknowledged`` as the
    first message of the subscription, carrying the request's id in
    ``_meta["io.modelcontextprotocol/subscriptionId"]``. Clients wait for that acknowledgement to
    know the stream is live and which changes the server agreed to report.
    """

    id = "MCP-FAIL-004"
    title = "subscriptions are acknowledged first"
    suite = "failure"
    severity = Severity.HIGH
    spec_ref = "basic/patterns/subscriptions#acknowledgment"
    eras = frozenset({Era.MODERN})
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        wanted = _filter(ctx.session.negotiation.capabilities, ctx.inventory.resources)
        if not wanted:
            raise NotApplicable("the server declares no listChanged or subscribe capability")
        conn = ctx.session.conn
        params, headers = ctx.session.prepare("subscriptions/listen", {"notifications": wanted})
        messages: list[Any]
        sub_id: Any
        refused = False
        if isinstance(conn, HttpConnection):
            status, messages = await conn.stream_events(
                "subscriptions/listen",
                params,
                headers=headers,
                timeout=LISTEN_WAIT,
                until=lambda m: m.method == ACKNOWLEDGED,
            )
            sub_id = conn.last_stream_id
            refused = status >= 400 or any(m.kind == "error" for m in messages)
        elif isinstance(conn, StdioConnection):
            mark = len(conn.notifications)
            dropped_before = conn.dropped["notifications"]
            try:
                reply = await conn.request("subscriptions/listen", params, timeout=LISTEN_WAIT)
                refused = reply.error is not None
            except RequestTimeout:
                pass  # expected: the subscription stays open
            sub_id = conn.last_request_id
            await conn.notify("notifications/cancelled", {"requestId": sub_id})
            messages = conn.notifications[mark:]
            if conn.dropped["notifications"] > dropped_before:
                raise NotApplicable("the server sent too many notifications to follow this one")
        else:  # pragma: no cover - only two transports exist
            raise NotApplicable("unknown transport")
        if refused:
            return [
                self.finding(
                    "subscriptions/listen was refused although the server declares "
                    f"{', '.join(sorted(wanted))}"
                )
            ]
        ours = [m for m in messages if _subscription_of(m) == sub_id]
        if not ours:
            return [
                self.finding(
                    f"no {ACKNOWLEDGED} with subscription id {sub_id!r} within {LISTEN_WAIT:g} s"
                )
            ]
        if ours[0].method != ACKNOWLEDGED:
            return [
                self.finding(
                    f"the first message of the subscription was {ours[0].method}, "
                    f"not {ACKNOWLEDGED}"
                )
            ]
        return []
