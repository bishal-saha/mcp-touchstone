"""Robustness: the server must survive bad input. Malformed messages (this module, safe in any
mode) and schema-guided input fuzzing (calls tools, so it follows the tool policy)."""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.fuzz import Case, mutations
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
        if isinstance(conn, StdioConnection):
            conn.match_null_id = False
            try:
                return await self._run(ctx)
            finally:
                conn.match_null_id = True
        return await self._run(ctx)

    async def _run(self, ctx: Context) -> list[Finding]:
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


FUZZ_TIMEOUT = 10.0
SLOW_TIMEOUT = 60.0  # one longer wait, to tell a slow tool from a hung one
MAX_HANGS = 2
MAX_FINDINGS = 10


@register
class InputFuzzing(Check):
    """Tools survive bad and unusual arguments, and reject invalid ones.

    For every tool the tool policy allows (safe mode: tools marked ``readOnlyHint``, plus
    ``--allow-tool``; sandbox mode: all), mcp-touchstone sends a fixed catalogue of inputs built
    from the tool's ``inputSchema``: missing required fields, ``null``, wrong types, out-of-range
    integers, a 100,000-character string, odd Unicode, a list instead of an object. A crash or a
    hang is high. A stack trace in the answer is medium. Accepting input the schema forbids, with
    no protocol error and no ``isError: true``, is medium: servers MUST validate tool inputs. Only
    inputs no coercion could rescue are judged that way.
    """

    id = "MCP-ROB-002"
    title = "tools survive and reject bad input"
    suite = "robustness"
    severity = Severity.MEDIUM
    spec_ref = "server/tools#error-handling; server/tools#security-considerations"
    late = True

    async def _slow_or_hung(self, session: Session, name: str, case: Case, wait: float) -> Finding:
        """A valid input got no answer within ``wait``: send it again with a long timeout. An
        answer means a slow tool (low); none means it hangs on valid input (medium: it might
        still be a tool that runs for minutes, so not high)."""
        try:
            await session.call(
                "tools/call", {"name": name, "arguments": case.arguments}, timeout=SLOW_TIMEOUT
            )
        except RequestTimeout:
            return self.finding(
                f"tool {name!r}: valid input got no answer within {SLOW_TIMEOUT:g} s, while the "
                "server still answers other requests (hung, or extremely slow)",
                severity=Severity.MEDIUM,
            )
        except TransportError as exc:
            return self.finding(
                f"tool {name!r}: the server crashed on valid input ({exc})", severity=Severity.HIGH
            )
        return self.finding(
            f"tool {name!r}: valid input took longer than {wait:g} s (a slow tool; the fuzzer "
            "skipped it)",
            severity=Severity.LOW,
        )

    async def run(self, ctx: Context) -> list[Finding]:
        session = ctx.session
        tools = [
            t
            for t in ctx.inventory.tools
            if isinstance(t, dict) and t.get("name") in session.allowed_tools
        ]
        if not tools:
            raise NotApplicable(
                "no tool may be called: safe mode calls only tools marked "
                "readOnlyHint (use --allow-tool, or --mode sandbox)"
            )
        if (problem := await still_alive(session)) is not None:
            raise NotApplicable(f"the server could not be fuzzed: {problem}")
        per_tool = max(1, ctx.fuzz_budget // len(tools))
        sent = 0
        findings: list[Finding] = []
        hangs = 0
        for tool in tools:
            name = tool["name"]
            answered = False  # has this tool answered any input yet?
            for case in mutations(tool.get("inputSchema"))[:per_tool]:
                if sent >= ctx.fuzz_budget:
                    break  # a hard cap: in sandbox or owner mode every call may have effects
                sent += 1
                where = f"tool {name!r}, {case.name}"
                try:
                    reply = await session.call(
                        "tools/call",
                        {"name": name, "arguments": case.arguments},
                        timeout=min(session.timeout, FUZZ_TIMEOUT),
                    )
                except RequestTimeout:
                    wait = min(session.timeout, FUZZ_TIMEOUT)
                    alive = await still_alive(session) is None
                    if alive and not answered and not case.invalid:
                        # Valid input, nothing answered yet, server fine otherwise: slow by
                        # design, or hung on every input. Wait once, much longer, to tell.
                        findings.append(await self._slow_or_hung(session, name, case, wait))
                        break
                    hangs += 1
                    detail = (
                        "hung on this input; the same tool answered other input"
                        if alive
                        else "hung, and the server stopped answering"
                    )
                    findings.append(
                        self.finding(f"{where}: no answer ({detail})", severity=Severity.HIGH)
                    )
                    if hangs >= MAX_HANGS:
                        return [
                            *findings,
                            self.finding(
                                "stopped fuzzing after repeated hangs", severity=Severity.INFO
                            ),
                        ]
                    continue
                except TransportError as exc:
                    return [
                        *findings,
                        self.finding(
                            f"{where}: the server crashed ({exc})", severity=Severity.HIGH
                        ),
                    ]
                answered = True
                # For valid input the result is the tool's own output (a log reader may return a
                # trace on purpose): only a protocol error is scanned then.
                scanned = [reply.error, reply.result] if case.invalid else [reply.error]
                if trace := stack_trace_in(scanned):
                    findings.append(
                        self.finding(f"{where}: the answer contains a stack trace", evidence=trace)
                    )
                result = reply.result if isinstance(reply.result, dict) else None
                accepted = (
                    reply.error is None
                    and result is not None
                    and (result.get("isError") is not True)
                )
                if case.judged and accepted:
                    findings.append(self.finding(f"{where}: accepted input its schema forbids"))
        if len(findings) > MAX_FINDINGS:
            more = len(findings) - MAX_FINDINGS
            findings = [*findings[:MAX_FINDINGS], self.finding(f"... and {more} more")]
        return findings
