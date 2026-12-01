"""Security: known attack patterns against the model and the client (design §5.2.5).

Tool poisoning and rug pulls attack the *model* through text the server controls; injection,
leaky errors and the HTTP checks attack the *server*. Every check here is a known-pattern check:
passing means none of these patterns was found, not that the server is safe.
"""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, Severity, register
from mcp_touchstone.poisoning import Signal, places, signals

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
    another tool, a mention of a secret file) are reported as low for a person to review; with
    ``--judge`` a model decides those. No tool is called.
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
            message = (
                f"{place.where}: hidden instruction ({kinds})"
                if severity > Severity.LOW
                else f"{place.where}: possible hidden instruction ({kinds}); review it"
            )
            evidence = " | ".join(s.evidence for s in found)
            findings.append(self.finding(message, evidence=evidence, severity=severity))
        findings.sort(key=lambda f: -f.severity)
        return capped(self, findings)
