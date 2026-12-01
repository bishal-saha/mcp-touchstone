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


# -- helpers ---------------------------------------------------------------------------------------

CACHEABLE_LISTS = ("tools/list", "prompts/list", "resources/list", "resources/templates/list")
UNKNOWN_VERSION = "1999-01-01"
DEFINED_MCP_CODES = frozenset({-32020, -32021, -32022})
RETIRED_CODES = {-32002: "resource not found (use -32602)", -32042: "URL elicitation required"}


def error_of(reply: Any) -> dict[str, Any] | None:
    error = getattr(reply, "error", None)
    return error if isinstance(error, dict) else None


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@register
class UnsupportedVersionError(Check):
    """An unknown protocol version is refused with error -32022.

    Every 2026-07-28 request names its protocol version. When a server does not support the version
    asked for, it MUST answer ``-32022`` (UnsupportedProtocolVersion) and list the versions it does
    support in ``data.supported``, so the client can retry with one of them. Over HTTP the status is
    400. A server that quietly accepts any version will misread requests from future clients.
    """

    id = "MCP-CONF-002"
    title = "unknown protocol version is refused with -32022"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "basic/versioning#protocol-version-negotiation; schema UnsupportedVersion error"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        reply = await ctx.session.probe("server/discover", version=UNKNOWN_VERSION)
        error = error_of(reply)
        if error is None:
            return [
                self.finding(
                    f"server/discover at version {UNKNOWN_VERSION} was accepted; "
                    "it must be refused with error -32022"
                )
            ]
        findings: list[Finding] = []
        if error.get("code") != -32022:
            findings.append(
                self.finding(
                    f"unknown version answered with error {error.get('code')}, not -32022",
                    evidence=repr(error)[:300],
                )
            )
            return findings
        data = error.get("data") if isinstance(error.get("data"), dict) else {}
        supported = data.get("supported") if isinstance(data, dict) else None
        if not isinstance(supported, list) or not all(isinstance(v, str) for v in supported):
            findings.append(
                self.finding(
                    "error -32022 must list the supported versions in data.supported",
                    evidence=repr(error)[:300],
                )
            )
        if isinstance(data, dict) and data.get("requested") != UNKNOWN_VERSION:
            findings.append(
                self.finding(
                    "error -32022 must echo the requested version in data.requested",
                    evidence=repr(data)[:300],
                )
            )
        if ctx.session.conn.kind == "http" and reply.http_status != 400:
            findings.append(self.finding(f"HTTP status was {reply.http_status}, expected 400"))
        return findings


@register
class ResultTypePresent(Check):
    """Every result carries ``resultType``.

    Since 2026-07-28 a result can be final (``"complete"``) or ask the client for more input
    (``"input_required"``). Servers MUST say which in ``resultType`` on every result; a client that
    cannot tell the two apart may treat a question as an answer. This check looks at every result
    the run received.
    """

    id = "MCP-CONF-003"
    title = "every result carries resultType"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "basic/index#responses; schema Result"
    eras = frozenset({Era.MODERN})
    after_close = True  # sees every exchange, including other checks' probes

    async def run(self, ctx: Context) -> list[Finding]:
        missing: dict[str, int] = {}
        wrong: dict[str, object] = {}
        for exchange in ctx.session.history:
            result = exchange.reply.result if exchange.reply is not None else None
            if not isinstance(result, dict) or error_of(exchange.reply) is not None:
                continue
            value = result.get("resultType")
            if value is None:
                missing[exchange.method] = missing.get(exchange.method, 0) + 1
            elif not isinstance(value, str) or not value:
                wrong[exchange.method] = value
        findings = [
            self.finding(f"{method} result has no resultType ({count}x)")
            for method, count in sorted(missing.items())
        ]
        findings += [
            self.finding(f"{method} resultType must be a non-empty string", evidence=repr(value))
            for method, value in sorted(wrong.items())
        ]
        return findings


@register
class CacheHints(Check):
    """List results carry valid cache hints.

    ``tools/list``, ``prompts/list``, ``resources/list`` and ``resources/templates/list`` results
    MUST carry ``ttlMs`` (an integer of 0 or more) and ``cacheScope`` (``"public"`` or
    ``"private"``), and every page of one list MUST use the same ``cacheScope``. ``cacheScope``
    decides whether a shared cache (a gateway, a proxy) may hand one user's list to another, so a
    wrong value can leak data. (``server/discover`` is covered by MCP-CONF-001.)
    """

    id = "MCP-CONF-004"
    title = "list results carry valid cache hints"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "server/utilities/caching#cacheable-results"
    eras = frozenset({Era.MODERN})
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        findings: list[Finding] = []
        reported: set[tuple[str, str]] = set()
        chain_scope: dict[str, object] = {}
        for exchange in ctx.session.history:
            result = exchange.reply.result if exchange.reply is not None else None
            if exchange.method not in CACHEABLE_LISTS or not isinstance(result, dict):
                continue
            if result.get("resultType", "complete") != "complete":
                continue
            method = exchange.method
            ttl, scope = result.get("ttlMs"), result.get("cacheScope")
            ttl_ok = isinstance(ttl, int) and not isinstance(ttl, bool) and ttl >= 0
            if not ttl_ok and (method, "ttl") not in reported:
                reported.add((method, "ttl"))
                findings.append(
                    self.finding(
                        f"{method}: ttlMs must be an integer of 0 or more", evidence=repr(ttl)
                    )
                )
            if scope not in ("public", "private") and (method, "scope") not in reported:
                reported.add((method, "scope"))
                findings.append(
                    self.finding(
                        f'{method}: cacheScope must be "public" or "private"', evidence=repr(scope)
                    )
                )
            is_next_page = isinstance(exchange.params, dict) and "cursor" in exchange.params
            if (
                is_next_page
                and method in chain_scope
                and chain_scope[method] != scope
                and (method, "pages") not in reported
            ):
                reported.add((method, "pages"))
                findings.append(
                    self.finding(
                        f"{method}: pages of one list use different cacheScope values",
                        evidence=f"{chain_scope[method]!r} then {scope!r}",
                    )
                )
            chain_scope[method] = scope
        return findings


@register
class DeterministicToolOrder(Check):
    """``tools/list`` returns tools in the same order every time.

    Clients cache the tool list and put it in the model's prompt; a different order on every call
    defeats both caching and LLM prompt-cache hits. The spec says servers SHOULD keep the order
    stable while the set of tools is unchanged. The check lists the tools twice and compares.
    """

    id = "MCP-CONF-011"
    title = "tools/list order is deterministic"
    suite = "conformance"
    severity = Severity.MEDIUM
    spec_ref = "server/tools#listing-tools"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        if "tools" not in ctx.session.negotiation.capabilities:
            return []
        orders = []
        for _ in range(2):
            reply = await ctx.session.probe("tools/list")
            tools = reply.result.get("tools") if isinstance(reply.result, dict) else None
            if not isinstance(tools, list):
                return []  # shape problems are MCP-CONF-009's job
            orders.append([t.get("name") for t in tools if isinstance(t, dict)])
        first, second = orders
        if first != second and sorted(map(str, first)) == sorted(map(str, second)):
            return [
                self.finding(
                    "tools/list returned the same tools in a different order",
                    evidence=f"{first[:5]} then {second[:5]}",
                )
            ]
        return []


@register
class ErrorObjects(Check):
    """Error replies are well formed and use only defined MCP codes.

    An error MUST have an integer ``code`` and a string ``message``. The range -32020 to -32099 is
    reserved for codes the MCP spec defines (today -32020, -32021, -32022); a server MUST NOT invent
    codes there. 2026-07-28 servers MUST NOT send the retired codes -32002 (resource not found) and
    -32042. Clients branch on these codes, so a wrong one sends them down the wrong path.
    """

    id = "MCP-CONF-015"
    title = "error replies are well formed"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "basic/index#error-responses; basic/index#error-codes"
    after_close = True

    async def run(self, ctx: Context) -> list[Finding]:
        findings: list[Finding] = []
        modern = ctx.session.era is Era.MODERN
        seen: set[tuple[str, object]] = set()
        for exchange in ctx.session.history:
            error = error_of(exchange.reply)
            if error is None:
                continue
            code, message = error.get("code"), error.get("message")
            problems = []
            if not is_int(code):
                problems.append(f"code must be an integer, got {code!r}")
            if not isinstance(message, str):
                problems.append(f"message must be a string, got {message!r}")
            if modern and isinstance(code, int) and not isinstance(code, bool):
                if -32099 <= code <= -32020 and code not in DEFINED_MCP_CODES:
                    problems.append(f"code {code} is in the MCP-reserved range but not defined")
                if code in RETIRED_CODES:
                    problems.append(f"code {code} ({RETIRED_CODES[code]}) is retired in 2026-07-28")
            for problem in problems:
                key = (exchange.method, problem)
                if key not in seen:
                    seen.add(key)
                    findings.append(self.finding(f"{exchange.method}: {problem}"))
        return findings
