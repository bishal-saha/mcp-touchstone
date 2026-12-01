"""Security: known attack patterns against the model and the client (design §5.2.5).

Tool poisoning and rug pulls attack the *model* through text the server controls; injection,
leaky errors and the HTTP checks attack the *server*. Every check here is a known-pattern check:
passing means none of these patterns was found, not that the server is safe.
"""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.inventory import list_all
from mcp_touchstone.poisoning import Signal, places, signals
from mcp_touchstone.rugpull import Diff, diff, read_pins, tool_map, write_pins
from mcp_touchstone.session import NegotiationError, Session
from mcp_touchstone.transport import TransportError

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
    Order changes are MCP-CONF-011's job.
    """

    id = "MCP-SEC-002"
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
        notes: list[str] = []
        final = await list_all(session, "tools/list", "tools", notes, session.timeout)
        listings = [*_listings(session), (tool_map(final), not notes)]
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
                pinned = read_pins(ctx.pins)
                tested = True
                findings += _change_findings(
                    self, diff(pinned, baseline), "differs from the pinned definition",
                    changed=Severity.HIGH, added=Severity.LOW,
                )  # fmt: skip
        if not tested:
            raise NotApplicable("no second connection possible and no --pins file")
        return capped(self, findings)
