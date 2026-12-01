"""Conformance checks: does the server follow the MCP specification?"""

from __future__ import annotations

from typing import Any

from mcp_touchstone.checks import Check, Context, Finding, Severity, register
from mcp_touchstone.protocol import Era


@register
class DiscoverResultShape(Check):
    """``server/discover`` returns a complete result.

    Modern servers MUST implement ``server/discover``. Its result lists the protocol versions the
    server supports and its capabilities, and like every 2026-07-28 result it carries
    ``resultType``; because it can be cached it also carries ``ttlMs`` and ``cacheScope``.
    Clients rely on all of these to pick a version and to cache safely.
    """

    id = "MCP-CONF-001"
    title = "server/discover result is complete"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "server/discover; schema DiscoverResult, CacheableResult, Result"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        result: dict[str, Any] = ctx.session.negotiation.discover_result or {}
        version = ctx.session.negotiation.version
        findings: list[Finding] = []

        versions = result.get("supportedVersions")
        if not isinstance(versions, list) or not versions:
            findings.append(self.finding("supportedVersions must be a non-empty list"))
        elif not all(isinstance(v, str) for v in versions):
            findings.append(
                self.finding("supportedVersions must contain only strings", evidence=repr(versions))
            )
        elif version not in versions:
            findings.append(
                self.finding(
                    f"supportedVersions does not include {version}, the version in use",
                    evidence=repr(versions),
                )
            )

        if not isinstance(result.get("capabilities"), dict):
            findings.append(self.finding("capabilities must be an object"))

        result_type = result.get("resultType")
        if result_type != "complete":
            findings.append(
                self.finding(
                    'resultType must be "complete" for server/discover', evidence=repr(result_type)
                )
            )

        ttl = result.get("ttlMs")
        if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl < 0:
            findings.append(
                self.finding("ttlMs must be an integer of 0 or more", evidence=repr(ttl))
            )

        scope = result.get("cacheScope")
        if scope not in ("public", "private"):
            findings.append(
                self.finding('cacheScope must be "public" or "private"', evidence=repr(scope))
            )
        return findings
