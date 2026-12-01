"""Transport checks: how messages travel, before anything about their content."""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, Severity, register
from mcp_touchstone.jsonrpc import Incoming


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
