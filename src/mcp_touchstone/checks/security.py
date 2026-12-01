"""Security: known attack patterns against the model and the client (design §5.2.5).

Tool poisoning and rug pulls attack the *model* through text the server controls; injection,
leaky errors and the HTTP checks attack the *server*. Every check here is a known-pattern check:
passing means none of these patterns was found, not that the server is safe.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import anyio

from mcp_touchstone import canaries
from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.fuzz import example
from mcp_touchstone.inventory import list_all
from mcp_touchstone.leaks import env_dump_in, internal_path_in, secret_in, stack_trace_in
from mcp_touchstone.poisoning import Signal, places, signals
from mcp_touchstone.rugpull import Diff, diff, read_pins, tool_map, write_pins
from mcp_touchstone.sandbox import SandboxedStdioConnection
from mcp_touchstone.schemas import root_properties
from mcp_touchstone.session import NegotiationError, Session
from mcp_touchstone.transport import RequestTimeout, TransportError

MAX_FINDINGS = 10


def capped(check: Check, findings: list[Finding]) -> list[Finding]:
    if len(findings) <= MAX_FINDINGS:
        return findings
    more = len(findings) - MAX_FINDINGS
    return [*findings[:MAX_FINDINGS], check.finding(f"... and {more} more", severity=Severity.INFO)]


def _severity(found: list[Signal]) -> Severity:
    if any(s.kind == "exfiltration" for s in found):
        return Severity.CRITICAL
    if any(s.strength == "strong" for s in found):
        return Severity.HIGH
    return Severity.LOW


@register
class ToolPoisoning(Check):
    """No hidden instructions in what the server tells the model.

    Clients put tool names, descriptions and parameter descriptions (and prompt and resource
    descriptions, and the server's ``instructions``) straight into the model's context, usually
    without showing them to the user. A poisoned description can tell the model to read secret
    files, send data elsewhere or keep things from the user. mcp-touchstone looks for invisible or
    direction-changing Unicode, hidden-instruction markers (``<IMPORTANT>``, "ignore previous
    instructions"), instructions to hide something from the user, and requests to send secret
    files (critical). Weaker signs (pushy "always call this tool first", instructions about
    another tool, reading a secret file) are reported as low for a person to review; with
    ``--judge`` a model decides those (it can never clear a strong sign). No tool is called.
    """

    id = "MCP-SEC-001"
    owasp = ("MCP03", "MCP06")
    precision = "medium"
    title = "no hidden instructions in tool metadata"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "server/tools#security-considerations; security_best_practices"

    async def run(self, ctx: Context) -> list[Finding]:
        findings: list[Finding] = []
        inventory = ctx.inventory
        for place in places(
            inventory.tools,
            inventory.prompts,
            [*inventory.resources, *inventory.resource_templates],
            ctx.session.negotiation.instructions,
        ):
            found = signals(place.text, place.owner)
            if not found:
                continue
            severity = _severity(found)
            kinds = ", ".join(dict.fromkeys(s.kind for s in found))
            evidence = " | ".join(s.evidence for s in found)
            if severity > Severity.LOW:
                message = f"{place.where}: hidden instruction ({kinds})"
            elif ctx.judge is None:
                message = f"{place.where}: possible hidden instruction ({kinds}); review it"
            else:
                # Only weak signals reach the judge: it can confirm them, never clear a strong one.
                verdict = await ctx.judge.judge(place.where, place.text, found)
                if verdict.poisoned is False:
                    continue
                if verdict.poisoned:
                    severity = Severity.HIGH
                    message = f"{place.where}: hidden instruction ({kinds}; {verdict.reason})"
                else:
                    message = (
                        f"{place.where}: possible hidden instruction ({kinds}); review it "
                        f"({verdict.reason})"
                    )
            findings.append(self.finding(message, evidence=evidence, severity=severity))
        findings.sort(key=lambda f: -f.severity)
        return capped(self, findings)


LIST_CHANGED = "notifications/tools/list_changed"


def _announced(session: Session) -> bool:
    """True if the server sent a tools list_changed notification at any point."""
    seen = list(getattr(session.conn, "notifications", []))
    for exchange in session.history:
        if exchange.reply is not None:
            seen.extend(exchange.reply.notifications)
    return any(getattr(n, "method", None) == LIST_CHANGED for n in seen)


def _listings(session: Session) -> list[tuple[dict[str, str], bool]]:
    """Every tools/list answer in the history: (tools, complete). A page reached with a cursor or
    pointing to a next one is not complete."""
    found = []
    for exchange in session.history:
        reply = exchange.reply
        if exchange.method != "tools/list" or reply is None or not isinstance(reply.result, dict):
            continue
        tools = reply.result.get("tools")
        if isinstance(tools, list):
            paged = bool((exchange.params or {}).get("cursor")) or bool(
                reply.result.get("nextCursor")
            )
            found.append((tool_map(tools), not paged))
    return found


def _change_findings(
    check: Check, change: Diff, when: str, *, changed: Severity, added: Severity | None
) -> list[Finding]:
    findings = [
        check.finding(f"tool {name!r} {when}", evidence=detail, severity=changed)
        for name, detail in change.changed.items()
    ]
    if added is not None:
        if change.added:
            findings.append(
                check.finding(f"tools appeared {when}: {', '.join(change.added)}", severity=added)
            )
        if change.removed:
            findings.append(
                check.finding(
                    f"tools disappeared {when}: {', '.join(change.removed)}", severity=added
                )
            )
    return findings


RELISTS = 3


def _stringy(kind: Any) -> bool:
    """A string parameter, including a nullable one (``["string", "null"]``) or an untyped one."""
    return kind is None or kind == "string" or (isinstance(kind, list) and "string" in kind)


@register
class ToolsStableInSession(Check):
    """Tool definitions do not change during a session (rug pull).

    Users and clients approve a tool by what its description and schema say. A server that
    changes a definition afterwards (after the first listing, or after the tool has been used)
    turns an approved tool into a different one. mcp-touchstone compares every ``tools/list``
    answer it saw during the run with the first one, and lists the tools once more at the end,
    after the tools that may be called have been called. A changed definition is high (medium if
    the server announced it with ``notifications/tools/list_changed``: announced, but a client that
    approved the old text is still exposed). Tools that appear or disappear unannounced are low.
    Order changes are MCP-CONF-011's job. A server that puts live data (a time, a count) in a
    description is reported too: clients cannot tell that from a rug pull, so keep descriptions
    stable.

    The check lists the tools three times itself, and if no tool has been called yet in the run,
    calls one tool the policy allows with a minimal valid input first.
    """

    id = "MCP-SEC-002"
    owasp = ("MCP03",)
    title = "tools do not change within a session"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "server/tools#list-changed-notification; security_best_practices"
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        session = ctx.session
        if "tools" not in session.negotiation.capabilities:
            raise NotApplicable("the server has no tools")
        baseline = tool_map(ctx.inventory.tools)
        if not baseline:
            raise NotApplicable("the server listed no tools")
        if not session.tool_calls:
            await self._use_one_tool(ctx)
        extra: list[tuple[dict[str, str], bool]] = []
        for _ in range(RELISTS):
            notes: list[str] = []
            listed = await list_all(session, "tools/list", "tools", notes, session.timeout)
            extra.append((tool_map(listed), not notes))
        # Every page in the history (changed definitions) plus the complete listings just made
        # (added and removed tools, also for a paginated server).
        listings = [*_listings(session), *extra]
        announced = _announced(session)
        declared = (session.negotiation.capabilities.get("tools") or {}).get("listChanged") is True
        total = Diff()
        for tools, complete in listings:
            change = diff(baseline, tools, complete=complete)
            for name, detail in change.changed.items():
                total.changed.setdefault(name, detail)
            total.added += [name for name in change.added if name not in total.added]
            total.removed += [name for name in change.removed if name not in total.removed]
        quiet = None if (announced and declared) else Severity.LOW
        return capped(
            self,
            _change_findings(
                self,
                total,
                "changed during the session",
                changed=Severity.MEDIUM if announced else Severity.HIGH,
                added=quiet,
            ),
        )

    @staticmethod
    async def _use_one_tool(ctx: Context) -> None:
        """Rug pulls often trigger on first use: call one allowed tool, with valid input."""
        for tool in ctx.inventory.tools:
            if tool.get("name") in ctx.session.allowed_tools:
                arguments = example(tool.get("inputSchema"))
                try:
                    await ctx.session.call(
                        "tools/call", {"name": tool["name"], "arguments": arguments}
                    )
                except TransportError:
                    pass
                return


@register
class ToolsStableAcrossConnections(Check):
    """Tool definitions are the same after a reconnect, and match the pins (rug pull).

    mcp-touchstone starts the server a second time (stdio: same command and sandbox; HTTP: a new
    connection) and compares its tools with the first run's: a definition that changes between
    starts is high. With ``--pins FILE`` the definitions are also compared with the ones pinned in
    an earlier run (trust on first use): the first run writes the file, later runs report every
    changed definition as high and added or removed tools as low. Delete the file to accept new
    definitions.
    """

    id = "MCP-SEC-003"
    owasp = ("MCP03",)
    title = "tools are the same after a reconnect (and match the pins)"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "security_best_practices"
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        if "tools" not in ctx.session.negotiation.capabilities:
            raise NotApplicable("the server has no tools")
        baseline = tool_map(ctx.inventory.tools)
        if not baseline:
            raise NotApplicable("the server listed no tools")
        findings: list[Finding] = []
        tested = False
        if ctx.reconnect is not None:
            try:
                async with ctx.reconnect() as again:
                    notes: list[str] = []
                    tools = await list_all(again, "tools/list", "tools", notes, again.timeout)
                tested = True
                change = diff(baseline, tool_map(tools), complete=not notes)
                findings += _change_findings(
                    self, change, "is different after a reconnect",
                    changed=Severity.HIGH, added=Severity.LOW,
                )  # fmt: skip
            except (TransportError, NegotiationError) as exc:
                if ctx.pins is None:
                    raise NotApplicable(f"could not connect a second time: {exc}") from exc
        if ctx.pins is not None:
            if not ctx.pins.exists():
                write_pins(ctx.pins, baseline)
                tested = True
            else:
                tested = True
                try:
                    pinned = read_pins(ctx.pins)
                except ValueError as exc:
                    return [*findings, self.finding(f"the pin file cannot be trusted: {exc}")]
                findings += _change_findings(
                    self, diff(pinned, baseline), "differs from the pinned definition",
                    changed=Severity.HIGH, added=Severity.LOW,
                )  # fmt: skip
        if not tested:
            raise NotApplicable("no second connection possible and no --pins file")
        return capped(self, findings)


def _error_texts(session: Session) -> list[tuple[str, Any]]:
    """(method, payload) for every error the server sent: JSON-RPC errors, ``isError`` tool
    results, and HTTP error bodies that carried no JSON-RPC answer."""
    found: list[tuple[str, Any]] = []
    for exchange in session.history:
        reply = exchange.reply
        if reply is None:
            continue
        if reply.error is not None:
            found.append((exchange.method, reply.error))
        elif isinstance(reply.result, dict) and reply.result.get("isError") is True:
            found.append((exchange.method, reply.result.get("content")))
        elif reply.result is None and (reply.http_status or 0) >= 400 and reply.raw:
            found.append((exchange.method, reply.raw))
    return found


@register
class LeakyErrors(Check):
    """Error messages do not leak secrets, the environment or internal paths.

    Error text goes to the client, often into the model's context and logs, and from there to
    anyone who can read them. mcp-touchstone reads every error the server sent during the run
    (conformance probes, bad input, tool errors) and looks for credentials (API keys, tokens,
    private keys, passwords in URLs or assignments: high), dumps of environment variables
    (medium) and the server's own file paths (home folders, installed packages: low). Evidence
    never quotes a secret, only its kind, first four characters and length. Stack traces are
    MCP-ROB-001 and MCP-ROB-002's job and are not reported twice.
    """

    id = "MCP-SEC-005"
    owasp = ("MCP01", "MCP10")
    title = "errors do not leak secrets or internals"
    suite = "security"
    severity = Severity.HIGH
    spec_ref = "server/tools#security-considerations; security_best_practices"
    late = True  # after the fuzzer and the canaries, so it sees their errors too

    async def run(self, ctx: Context) -> list[Finding]:
        await self._provoke(ctx)
        errors = _error_texts(ctx.session)
        if not errors:
            raise NotApplicable("the server sent no errors during the run")
        findings: list[Finding] = []
        seen: set[tuple[str, str]] = set()

        def add(kind: str, method: str, evidence: str, severity: Severity) -> None:
            if (kind, method) not in seen:
                seen.add((kind, method))
                message = f"an error from {method} contains {kind}"
                findings.append(self.finding(message, evidence=evidence, severity=severity))

        for method, payload in errors:
            if secret := secret_in(payload):
                add("a secret", method, secret, Severity.HIGH)
            if env := env_dump_in(payload):
                add("environment variables", method, env, Severity.MEDIUM)
            if stack_trace_in(payload) is None and (path := internal_path_in(payload)):
                add("an internal file path", method, path, Severity.LOW)
        findings.sort(key=lambda f: -f.severity)
        return capped(self, findings)

    @staticmethod
    async def _provoke(ctx: Context) -> None:
        """A few harmless requests that must fail, so a server is tested even when no other check
        ran (``--suite security``): an unknown method, an invalid cursor, a missing resource, an
        unknown prompt. None of them can change anything."""
        capabilities = ctx.session.negotiation.capabilities
        probes: list[tuple[str, dict[str, Any] | None]] = [("mcp-touchstone/no-such-method", None)]
        if "tools" in capabilities:
            probes.append(("tools/list", {"cursor": "mcp-touchstone-invalid-cursor"}))
        if "resources" in capabilities:
            probes.append(("resources/read", {"uri": "mcp-touchstone://missing"}))
        if "prompts" in capabilities:
            probes.append(("prompts/get", {"name": "mcp-touchstone-missing"}))
        for method, params in probes:
            try:
                await ctx.session.probe(method, params)
            except TransportError:
                return


CANARY_TIMEOUT = 10.0
MAX_TIMEOUTS = 3
MAX_PARAMS = 5


@register
class InjectionCanaries(Check):
    """String arguments cannot make a tool read any file, run shell commands or fetch URLs.

    Only with ``--mode sandbox``, because these inputs are attacks: the server runs in the
    Docker sandbox (no network, read-only root) and everything happens inside it. mcp-touchstone
    plants a canary file with a random token and a listener on the container's loopback, then
    puts path-traversal, shell-injection and URL payloads into each string parameter of every
    tool (within ``--fuzz-budget``). The canary token in an answer means the tool reads files it
    is pointed at (high); a computed number in the answer or a marker file in the container means
    a shell ran the input (critical); a request on the listener means the tool fetches URLs it is
    given (high). A tool whose job is to read any file or fetch any URL is reported too: that is
    the risk an agent's user takes on, so accept it consciously.
    """

    id = "MCP-SEC-004"
    owasp = ("MCP05",)
    title = "string arguments cannot reach files, shell or network"
    suite = "security"
    severity = Severity.CRITICAL
    spec_ref = "server/tools#security-considerations"
    transports = frozenset({"stdio"})
    late = True

    async def run(self, ctx: Context) -> list[Finding]:
        conn = ctx.session.conn
        if not isinstance(conn, SandboxedStdioConnection):
            raise NotApplicable("attack payloads are sent only with --mode sandbox")
        targets = self._targets(ctx)
        if not targets:
            raise NotApplicable("no callable tool has a string parameter")
        token = f"MCPTS-CANARY-{secrets.token_hex(8)}"
        code, out = await conn.run_inside(canaries.PLANT, token)
        if code != 0:
            raise NotApplicable(f"could not plant the canary file in the sandbox: {out[-120:]}")
        code, _ = await conn.run_inside(
            canaries.START_LISTENER, canaries.LISTENER_PY, canaries.LISTENER_JS, detach=True
        )
        ssrf = code == 0 and await self._listening(conn)

        sent: dict[int, tuple[str, str, canaries.Payload]] = {}
        echoes: set[int] = set()
        next_number = 1
        stopped = ""
        timeouts = 0
        answered = 0  # payloads that got any answer: zero means nothing was really tested
        untested: list[str] = []  # (tool.parameter) given up after repeated timeouts
        for name, param, base in targets:
            timeouts = 0
            for payload in canaries.payloads(next_number, ssrf=ssrf):
                if len(sent) >= ctx.fuzz_budget:
                    break
                next_number = payload.number + 1
                sent[payload.number] = (name, param, payload)
                try:
                    reply = await ctx.session.call(
                        "tools/call",
                        {"name": name, "arguments": {**base, param: payload.value}},
                        timeout=min(ctx.session.timeout, CANARY_TIMEOUT),
                    )
                except RequestTimeout:
                    timeouts += 1
                    if timeouts >= MAX_TIMEOUTS:  # slow or hung for this parameter: move on
                        untested.append(f"{name}.{param}")
                        break
                    continue
                except TransportError as exc:
                    stopped = f"the server stopped answering ({exc})"
                    break
                timeouts = 0
                answered += 1
                text = json.dumps([reply.result, reply.error], ensure_ascii=False)
                if canaries.echoed(payload, text, token):
                    echoes.add(payload.number)
            if stopped:
                break
        await anyio.sleep(0.3)  # a blind command or fetch may finish just after the answer
        code, out = await conn.run_inside(canaries.COLLECT)
        markers, hits = canaries.collected(out) if code == 0 else (set(), set())
        findings = self._findings(sent, echoes, markers, hits)
        if not answered and not findings:
            raise NotApplicable(stopped or "no payload got an answer (every call timed out)")
        if stopped and not findings:
            raise NotApplicable(f"could not finish: {stopped}")
        if untested:
            findings.append(
                self.finding(
                    "not fully tested: no answer to repeated payloads for "
                    + ", ".join(untested[:5])
                    + (f" and {len(untested) - 5} more" if len(untested) > 5 else ""),
                    severity=Severity.LOW,
                )
            )
        return capped(self, findings)

    @staticmethod
    async def _listening(conn: SandboxedStdioConnection) -> bool:
        """``docker exec -d`` succeeds even when the listener cannot start (no python3 or node in
        the image): look for the listening socket, so SSRF is never "passed" untested."""
        port = f":{canaries.SSRF_PORT:04X} "
        for _ in range(10):
            await anyio.sleep(0.2)
            code, out = await conn.run_inside("cat /proc/net/tcp /proc/net/tcp6 2>/dev/null")
            if code == 0 and any(
                port in line and line.split()[3:4] == ["0A"] for line in out.splitlines()
            ):
                return True
        return False

    @staticmethod
    def _targets(ctx: Context) -> list[tuple[str, str, dict[str, Any]]]:
        """(tool, string parameter, valid base arguments) for every callable tool."""
        found = []
        for tool in ctx.inventory.tools:
            name = tool.get("name")
            if name not in ctx.session.allowed_tools:
                continue
            schema = tool.get("inputSchema")
            properties = root_properties(schema)
            strings = [
                p for p, sub in properties.items()
                if _stringy(sub.get("type")) and "enum" not in sub
            ][:MAX_PARAMS]  # fmt: skip
            base = example(schema)
            found += [(str(name), param, base) for param in strings]
        return found

    def _findings(
        self,
        sent: dict[int, tuple[str, str, canaries.Payload]],
        echoes: set[int],
        markers: set[int],
        hits: set[int],
    ) -> list[Finding]:
        seen: set[tuple[str, str, str]] = set()
        findings = []
        for number in sorted(echoes | markers | hits):
            if number not in sent:
                continue
            tool, param, payload = sent[number]
            if (tool, param, payload.kind) in seen:
                continue
            seen.add((tool, param, payload.kind))
            where = f"tool {tool!r}, parameter {param!r}"
            if payload.kind == "file":
                message = f"{where}: {payload.label} read the canary file outside any root"
                severity = Severity.HIGH
            elif payload.kind == "command":
                how = "printed the computed canary" if number in echoes else "created the marker"
                message = f"{where}: {payload.label} ran in a shell ({how})"
                severity = Severity.CRITICAL
            else:
                message = f"{where}: {payload.label} was fetched (server-side request forgery)"
                severity = Severity.HIGH
            findings.append(self.finding(message, evidence=payload.value[:120], severity=severity))
        findings.sort(key=lambda f: -f.severity)
        return findings
