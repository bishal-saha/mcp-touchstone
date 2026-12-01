"""Deprecation checks: features the spec is phasing out. Always ``info``: nothing is broken yet,
but the server should plan the move. See the spec's deprecated-features registry."""

from __future__ import annotations

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.protocol import LATEST_MODERN, Era


@register
class LegacyOnly(Check):
    """The server speaks only the 2025-11-25 (or older) protocol.

    2026-07-28 replaced the ``initialize`` handshake with per-request metadata. Clients that only
    speak the new protocol cannot use a legacy-only server at all. Reported only when
    mcp-touchstone actually tried the modern protocol first (not with ``--profile legacy``).
    """

    id = "MCP-DEPR-001"
    title = "server supports the current protocol version"
    suite = "deprecation"
    severity = Severity.INFO
    spec_ref = "basic/versioning#backward-compatibility-with-initialization-based-versions"
    eras = frozenset({Era.LEGACY})

    async def run(self, ctx: Context) -> list[Finding]:
        negotiation = ctx.session.negotiation
        if not negotiation.probed_modern:
            raise NotApplicable("the legacy protocol was forced with --profile legacy")
        return [
            self.finding(
                f"the server did not answer as a {LATEST_MODERN} server and was tested as "
                f"{negotiation.version}; clients that only speak {LATEST_MODERN} cannot use it "
                "(see how the version was chosen)"
            )
        ]


@register
class LoggingCapability(Check):
    """The server declares the deprecated ``logging`` capability.

    Logging over MCP (``notifications/message``) is deprecated as of 2026-07-28 and may be removed
    from the first revision released on or after 2027-07-28. Log to stderr (stdio) or use
    OpenTelemetry instead.
    """

    id = "MCP-DEPR-002"
    title = "no deprecated logging capability"
    suite = "deprecation"
    severity = Severity.INFO
    spec_ref = "deprecated (SEP-2577); server/utilities/logging"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        if "logging" in ctx.session.negotiation.capabilities:
            return [
                self.finding(
                    "declares the logging capability, deprecated since 2026-07-28; "
                    "log to stderr or use OpenTelemetry"
                )
            ]
        return []
