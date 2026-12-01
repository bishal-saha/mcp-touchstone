"""Robustness: the server must survive bad input. Malformed messages (this module, safe in any
mode) and schema-guided input fuzzing (calls tools, so it follows the tool policy)."""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, Severity, register
from mcp_touchstone.leaks import stack_trace_in
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Session
from mcp_touchstone.transport import RequestTimeout, TransportError
from mcp_touchstone.transport.http import HttpConnection
from mcp_touchstone.transport.stdio import StdioConnection

# (name, raw message). None of these can make a server act: the worst they can do is break it.
MALFORMED: list[tuple[str, bytes]] = [
    ("not JSON", b"this is not json"),
    ("truncated JSON", b'{"jsonrpc":"2.0","id":901,"method":"tools/list"'),
    ('wrong "jsonrpc" version', b'{"jsonrpc":"1.0","id":902,"method":"tools/list"}'),
    ("id is an object", b'{"jsonrpc":"2.0","id":{"x":1},"method":"tools/list"}'),
    ("method is a number", b'{"jsonrpc":"2.0","id":904,"method":42}'),
    ("a JSON-RPC batch (removed from MCP)", b'[{"jsonrpc":"2.0","id":905,"method":"tools/list"}]'),
    ("no method, result or error", b'{"jsonrpc":"2.0","id":906}'),
    ("JSON null", b"null"),
]
ALIVE_TIMEOUT = 5.0


async def still_alive(session: Session) -> str | None:
    """None if the server answers a normal request, else why not."""
    era_probe = "server/discover" if session.era is Era.MODERN else "ping"
    method = "tools/list" if "tools" in session.negotiation.capabilities else era_probe
    try:
        await session.probe(method, timeout=ALIVE_TIMEOUT)
    except RequestTimeout:
        return f"it stopped answering ({method} got no reply within {ALIVE_TIMEOUT:g} s)"
    except TransportError as exc:
        return f"it stopped working ({exc})"
    return None


@register
class MalformedMessages(Check):
    """The server survives malformed messages and keeps answering.

    Clients have bugs, proxies cut messages short, and attackers send garbage on purpose. A
    server must answer a malformed message with an error (or ignore it), never crash or stop
    answering. mcp-touchstone sends eight broken messages (not JSON, truncated, wrong version,
    bad id, numeric method, a batch, nothing to do, ``null``) and checks after each that the
    server still answers a normal request. Over HTTP a 5xx answer to bad input, and over any
    transport a stack trace in the answer, are reported too. No tool is called.
    """

    id = "MCP-ROB-001"
    title = "survives malformed messages"
    suite = "robustness"
    severity = Severity.HIGH
    spec_ref = "JSON-RPC 2.0 error handling; basic/index#messages"
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        conn = ctx.session.conn
        findings: list[Finding] = []
        for name, frame in MALFORMED:
            if isinstance(conn, StdioConnection):
                stray_before = len(conn.stray)
                try:
                    await conn.send_raw(frame + b"\n")
                except TransportError as exc:
                    return [*findings, self.finding(f"the server died before {name}: {exc}")]
                problem = await still_alive(ctx.session)
                for message in conn.stray[stray_before:]:
                    if trace := stack_trace_in(message.payload):
                        findings.append(
                            self.finding(
                                f"the answer to {name} contains a stack trace",
                                evidence=trace,
                                severity=Severity.MEDIUM,
                            )
                        )
            elif isinstance(conn, HttpConnection):
                version = {"MCP-Protocol-Version": ctx.session.negotiation.version}
                try:
                    status, body = await conn.post_raw(frame, headers=version)
                except TransportError as exc:
                    status, body = 0, str(exc)
                if status >= 500:
                    findings.append(
                        self.finding(
                            f"{name} got HTTP {status}; bad input is a 4xx",
                            severity=Severity.MEDIUM,
                        )
                    )
                if trace := stack_trace_in(body):
                    findings.append(
                        self.finding(
                            f"the answer to {name} contains a stack trace",
                            evidence=trace,
                            severity=Severity.MEDIUM,
                        )
                    )
                problem = await still_alive(ctx.session)
            else:  # pragma: no cover - only two transports exist
                return []
            if problem is not None:
                findings.append(self.finding(f"after {name}, {problem}"))
                break  # a dead server cannot be tested further
        return findings
