"""Transport checks: how messages travel, before anything about their content."""

from __future__ import annotations

from typing import Any, ClassVar

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.jsonrpc import Incoming
from mcp_touchstone.protocol import Era, is_modern, modern_meta
from mcp_touchstone.session import modern_headers
from mcp_touchstone.transport.http import HttpConnection


@register
class StdoutOnlyMessages(Check):
    """stdout must carry MCP messages only.

    The stdio spec says the server MUST NOT write anything to stdout that is not a valid MCP
    message. A log line on stdout is the most common way a stdio server breaks its client: the
    client tries to parse it as JSON-RPC and either fails or drops the connection. Logs belong on
    stderr.
    """

    id = "MCP-TRAN-001"
    title = "stdout carries only MCP messages"
    suite = "transport"
    severity = Severity.HIGH
    spec_ref = "basic/transports/stdio"
    transports = frozenset({"stdio"})

    async def run(self, ctx: Context) -> list[Finding]:
        noise: list[Incoming] = getattr(ctx.session.conn, "stdout_noise", [])
        if not noise:
            return []
        lines = "\n".join(_clip(message.raw) for message in noise[:3])
        count = len(noise)
        what = (
            "1 line that is not an MCP message"
            if count == 1
            else (f"{count} lines that are not MCP messages")
        )
        return [
            self.finding(
                f"the server wrote {what} to stdout; write logs to stderr",
                evidence=lines,
            )
        ]


def _clip(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


# -- Streamable HTTP -------------------------------------------------------------------------------

HEADER_MISMATCH = -32020


def _http_rejection(reply: Any) -> str | None:
    """Why a reply is not the required "400 + -32020", or None when it is."""
    error = reply.error if isinstance(reply.error, dict) else None
    code = error.get("code") if error is not None else None
    if reply.http_status == 400 and code == HEADER_MISMATCH:
        return None
    got = f"HTTP {reply.http_status}" + (f", error {code}" if code is not None else ", no error")
    return f"expected HTTP 400 with error -32020, got {got}"


class _HeaderCheck(Check):
    """Shared shape of the header-validation checks: send one request with bad headers.

    The serious failure is a server that *executes* such a request: a gateway that trusts the
    headers then enforces policy on a different call than the one that runs. That is always a
    finding. ``strict`` checks also require the exact answer the spec gives (400 + -32020). The
    version-header checks are not strict, because a dual-era server may legitimately route a
    request without a modern version header to its 2025-11-25 handling, which rejects it
    differently (for example "missing session id").
    """

    strict: ClassVar[bool] = True

    suite = "transport"
    severity = Severity.HIGH
    spec_ref = "basic/transports/streamable-http#server-validation"
    eras = frozenset({Era.MODERN})
    transports = frozenset({"http"})
    what: ClassVar[str]

    async def bad_request(self, ctx: Context) -> Any:
        raise NotImplementedError

    async def run(self, ctx: Context) -> list[Finding]:
        reply = await self.bad_request(ctx)
        if reply.result is not None and reply.error is None:
            return [
                self.finding(
                    f"{self.what}: the server executed the request "
                    f"(HTTP {reply.http_status}) instead of rejecting it"
                )
            ]
        problem = _http_rejection(reply)
        if problem is None or not self.strict:
            return []
        return [self.finding(f"{self.what}: {problem}")]


def _headers(ctx: Context, method: str, params: dict[str, Any] | None = None) -> dict[str, str]:
    version = ctx.session.negotiation.version
    full = dict(params or {})
    full["_meta"] = modern_meta(version)
    return modern_headers(method, full, version)


@register
class MethodHeaderMismatch(_HeaderCheck):
    """A request whose ``Mcp-Method`` header differs from its body is rejected.

    Gateways and load balancers route, rate-limit and authorise on the ``Mcp-Method`` header
    without reading the body. If the server then executes the body's method, a client can pass
    one call through the gateway's policy and run another. The server MUST compare them and answer
    400 with error -32020 (HeaderMismatch).
    """

    id = "MCP-TRAN-002"
    title = "Mcp-Method header must match the body"
    what = "Mcp-Method says tools/list, body says server/discover"

    async def bad_request(self, ctx: Context) -> Any:
        headers = {**_headers(ctx, "server/discover"), "Mcp-Method": "tools/list"}
        return await ctx.session.probe("server/discover", headers=headers)


@register
class MissingVersionHeader(_HeaderCheck):
    """A request without the ``MCP-Protocol-Version`` header is rejected.

    Every 2026-07-28 HTTP request MUST carry ``MCP-Protocol-Version``. Intermediaries use it to know
    whether the other MCP headers were validated; a server that accepts requests without it lets
    them trust unvalidated headers.
    """

    id = "MCP-TRAN-003"
    title = "MCP-Protocol-Version header is required"
    what = "request without MCP-Protocol-Version"
    strict = False

    async def bad_request(self, ctx: Context) -> Any:
        headers = _headers(ctx, "server/discover")
        del headers["MCP-Protocol-Version"]
        return await ctx.session.probe("server/discover", headers=headers)


@register
class VersionHeaderMismatch(_HeaderCheck):
    """A request whose version header differs from the version in ``_meta`` is rejected.

    The ``MCP-Protocol-Version`` header MUST equal ``_meta``'s protocol version; otherwise the
    server MUST answer 400 with -32020. Without this, a proxy and the server can disagree about
    which protocol rules apply to the same request.
    """

    id = "MCP-TRAN-004"
    title = "MCP-Protocol-Version header must match _meta"
    what = "MCP-Protocol-Version header 2025-11-25, _meta says 2026-07-28"
    strict = False

    async def bad_request(self, ctx: Context) -> Any:
        headers = {**_headers(ctx, "server/discover"), "MCP-Protocol-Version": "2025-11-25"}
        return await ctx.session.probe("server/discover", headers=headers)


@register
class NameHeaderMismatch(_HeaderCheck):
    """A request whose ``Mcp-Name`` header differs from the body's name or URI is rejected.

    ``Mcp-Name`` mirrors which tool, prompt or resource a request targets, so gateways can apply
    per-tool policy. The server MUST reject a mismatch with 400 and -32020. mcp-touchstone tests it
    with ``prompts/get`` or ``resources/read`` (never ``tools/call``, which could change data).
    """

    id = "MCP-TRAN-005"
    title = "Mcp-Name header must match the body"
    what = "Mcp-Name header names a different target than the body"

    async def bad_request(self, ctx: Context) -> Any:
        inv = ctx.inventory
        if inv.prompts and isinstance(inv.prompts[0].get("name"), str):
            method, params = "prompts/get", {"name": inv.prompts[0]["name"]}
        elif inv.resources and isinstance(inv.resources[0].get("uri"), str):
            method, params = "resources/read", {"uri": inv.resources[0]["uri"]}
        else:
            raise NotApplicable("no prompt or resource to name (tools/call is never sent)")
        headers = {**_headers(ctx, method, params), "Mcp-Name": "mcp-touchstone-other-name"}
        return await ctx.session.probe(method, params, headers=headers)


@register
class GetRefused(Check):
    """A GET on the MCP endpoint is refused.

    2026-07-28 removed the long-lived GET stream. A server that only speaks 2026-07-28 SHOULD
    answer GET with 405 Method Not Allowed, so an older client fails fast instead of waiting on a
    stream that will never carry anything. A dual-era server may answer with its 2025-11-25 rules
    instead (for example 400 without a session), so any 4xx passes; a success does not.
    """

    id = "MCP-TRAN-006"
    title = "GET on the MCP endpoint is refused"
    suite = "transport"
    severity = Severity.MEDIUM
    spec_ref = "basic/transports/streamable-http#earlier-streamable-http-revisions"
    eras = frozenset({Era.MODERN})
    transports = frozenset({"http"})

    async def run(self, ctx: Context) -> list[Finding]:
        conn = ctx.session.conn
        if not isinstance(conn, HttpConnection):  # pragma: no cover - transports excludes stdio
            raise NotApplicable("not an HTTP connection")
        discover = ctx.session.negotiation.discover_result or {}
        listed = discover.get("supportedVersions")
        if isinstance(listed, list) and any(
            isinstance(v, str) and not is_modern(v) for v in listed
        ):
            raise NotApplicable("the server also supports 2025-11-25, whose GET stream is allowed")
        status = await conn.http_get()
        if 400 <= status < 500:
            return []
        return [self.finding(f"GET answered with HTTP {status}, expected 405")]


@register
class NoSessionIds(Check):
    """A 2026-07-28 server does not hand out session ids.

    Sessions (``Mcp-Session-Id``) were removed in 2026-07-28: every request stands alone. A modern
    server SHOULD neither mint nor echo session ids; clients that see one may wrongly pin
    themselves to one server instance.
    """

    id = "MCP-TRAN-007"
    title = "no Mcp-Session-Id from a modern server"
    suite = "transport"
    severity = Severity.MEDIUM
    spec_ref = "basic/transports/streamable-http#earlier-streamable-http-revisions"
    eras = frozenset({Era.MODERN})
    transports = frozenset({"http"})
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        for exchange in ctx.session.history:
            if exchange.probe:
                continue  # a deliberately odd probe may land in a dual-era server's legacy path
            headers = exchange.reply.http_headers if exchange.reply is not None else None
            if headers and any(k.lower() == "mcp-session-id" for k in headers):
                return [self.finding(f"{exchange.method} returned an Mcp-Session-Id header")]
        return []


@register
class NotificationAccepted(Check):
    """A notification POST is answered with 202 Accepted.

    In 2025-11-25 Streamable HTTP, a POST that carries a notification (such as
    ``notifications/initialized``) MUST get 202 Accepted with no body. Other answers make clients
    think the session failed to start.
    """

    id = "MCP-TRAN-008"
    title = "notifications are answered with 202"
    suite = "transport"
    severity = Severity.HIGH
    spec_ref = "2025-11-25 basic/transports#sending-messages-to-the-server"
    eras = frozenset({Era.LEGACY})
    transports = frozenset({"http"})

    async def run(self, ctx: Context) -> list[Finding]:
        statuses = getattr(ctx.session.conn, "notify_statuses", [])
        return [
            self.finding(f"{method} answered with HTTP {status}, expected 202")
            for method, status in statuses
            if status != 202
        ]


@register
class ExitsOnEof(Check):
    """A stdio server exits when its stdin is closed.

    Closing stdin is the only portable way to tell a stdio server to stop, and the spec says
    servers SHOULD exit promptly when stdin reaches end-of-file. A server that needs a signal
    lingers after every client disconnect, and on Windows (no signals) it may never stop.
    """

    id = "MCP-TRAN-009"
    title = "server exits when stdin closes"
    suite = "transport"
    severity = Severity.MEDIUM
    spec_ref = "basic/transports/stdio#shutdown"
    transports = frozenset({"stdio"})
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        shutdown = getattr(ctx.session.conn, "shutdown", None)
        if shutdown in ("terminate", "kill"):
            how = "SIGTERM" if shutdown == "terminate" else "SIGKILL"
            return [
                self.finding(
                    f"the server kept running after stdin closed; it stopped only after {how}"
                )
            ]
        return []
