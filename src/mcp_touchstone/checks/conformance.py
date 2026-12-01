"""Conformance checks: does the server follow the MCP specification?"""

from __future__ import annotations

from typing import Any

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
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

CACHEABLE = (
    "tools/list",
    "prompts/list",
    "resources/list",
    "resources/templates/list",
    "resources/read",
)
UNKNOWN_VERSION = "1999-01-01"
# Core result types. Extensions may add more, but only once negotiated; mcp-touchstone declares
# no extensions, so a server must not send it any other value.
KNOWN_RESULT_TYPES = ("complete", "input_required")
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
        earlier = len(ctx.session.history)
        reply = await ctx.session.probe("server/discover", version=UNKNOWN_VERSION)
        error = error_of(reply)
        if error is None:
            # Every 2026-07-28 request carries its version: a server that checks it only on the
            # first request of a connection fails here, so the message says how many came first.
            return [
                self.finding(
                    f"server/discover at version {UNKNOWN_VERSION} was accepted after {earlier} "
                    "earlier request(s) on this connection; every request's version must be "
                    "checked, and an unknown one refused with error -32022"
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
            elif value not in KNOWN_RESULT_TYPES:
                wrong[exchange.method] = value
        findings = [
            self.finding(f"{method} result has no resultType ({count}x)")
            for method, count in sorted(missing.items())
        ]
        findings += [
            self.finding(
                f'{method}: resultType must be "complete" or "input_required" (no extension '
                "that adds others was negotiated)",
                evidence=repr(value),
            )
            for method, value in sorted(wrong.items())
        ]
        return findings


@register
class CacheHints(Check):
    """List and resource-read results carry valid cache hints.

    ``tools/list``, ``prompts/list``, ``resources/list``, ``resources/templates/list`` and
    ``resources/read`` results MUST carry ``ttlMs`` (an integer of 0 or more) and ``cacheScope``
    (``"public"`` or ``"private"``), and every page of one list MUST use the same
    ``cacheScope``. ``cacheScope`` decides whether a shared cache (a gateway, a proxy) may hand
    one user's result to another, so a wrong value can leak data. (``server/discover`` is covered
    by MCP-CONF-001.)
    """

    id = "MCP-CONF-004"
    title = "cacheable results carry valid cache hints"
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
            if exchange.method not in CACHEABLE or not isinstance(result, dict):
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
            raise NotApplicable("the server has no tools")
        orders = []
        for _ in range(2):
            reply = await ctx.session.probe("tools/list")
            tools = reply.result.get("tools") if isinstance(reply.result, dict) else None
            if not isinstance(tools, list):
                raise NotApplicable("tools/list gave no list (see MCP-CONF-009)")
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
                if -32099 <= code <= -32020 and code not in DEFINED_MCP_CODES | set(RETIRED_CODES):
                    problems.append(f"code {code} is in the MCP-reserved range but not defined")
                if code in RETIRED_CODES:
                    problems.append(f"code {code} ({RETIRED_CODES[code]}) is retired in 2026-07-28")
            for problem in problems:
                key = (exchange.method, problem)
                if key not in seen:
                    seen.add(key)
                    findings.append(self.finding(f"{exchange.method}: {problem}"))
        return findings


UNKNOWN_METHOD = "mcp-touchstone/no-such-method"
INVALID_CURSOR = "mcp-touchstone-invalid-cursor"
MISSING_URI = "mcp-touchstone://missing/resource"
MISSING_PROMPT = "mcp-touchstone-no-such-prompt"
MAX_SHAPE_FINDINGS = 5


def code_of(reply: Any) -> object:
    error = error_of(reply)
    return error.get("code") if error is not None else None


@register
class UnknownMethod(Check):
    """A method the server does not have is answered with error -32601.

    JSON-RPC reserves -32601 (Method not found) for this. Clients use it to tell "not supported"
    from "it worked". Over 2026-07-28 HTTP the status MUST also be 404, with the -32601 body so a
    client can tell it apart from a 404 of a server that has no MCP endpoint at all.
    """

    id = "MCP-CONF-007"
    title = "unknown method is answered with -32601"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "basic/index#error-codes; basic/transports/streamable-http#protocol-version-header"

    async def run(self, ctx: Context) -> list[Finding]:
        reply = await ctx.session.probe(UNKNOWN_METHOD)
        code = code_of(reply)
        findings: list[Finding] = []
        if code is None:
            findings.append(
                self.finding(
                    f"{UNKNOWN_METHOD} was answered without an error", evidence=reply.raw[:300]
                )
            )
        elif code != -32601:
            findings.append(self.finding(f"{UNKNOWN_METHOD} gave error {code}, expected -32601"))
        modern_http = ctx.session.conn.kind == "http" and ctx.session.era is Era.MODERN
        if modern_http and reply.http_status != 404:
            findings.append(self.finding(f"HTTP status was {reply.http_status}, expected 404"))
        return findings


@register
class ListItemShapes(Check):
    """Listed tools, resources and prompts have the fields clients rely on.

    Every tool needs a string ``name`` and an ``inputSchema`` that is a JSON Schema object (never
    ``null``); every prompt a ``name``; every resource a ``uri`` and a ``name``; every resource
    template a ``uriTemplate`` and a ``name``. A client that cannot read one entry often drops the
    whole list.
    """

    id = "MCP-CONF-009"
    title = "listed items have the required fields"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "server/tools#tool; server/resources; server/prompts; schema Tool, Resource, Prompt"

    async def run(self, ctx: Context) -> list[Finding]:
        inv = ctx.inventory
        problems: list[str] = [
            note for note in inv.notes if "not an object" in note or "has no" in note
        ]
        for i, tool in enumerate(inv.tools):
            label = _label(tool, "name", f"tool #{i + 1}")
            if not _text(tool.get("name")):
                problems.append(f"{label}: name must be a non-empty string")
            if not isinstance(tool.get("inputSchema"), dict):
                problems.append(
                    f"{label}: inputSchema must be a JSON Schema object, "
                    f"got {tool.get('inputSchema')!r}"
                )
        for i, prompt in enumerate(inv.prompts):
            if not _text(prompt.get("name")):
                problems.append(f"prompt #{i + 1}: name must be a non-empty string")
            arguments = prompt.get("arguments")
            if arguments is not None and not (
                isinstance(arguments, list)
                and all(isinstance(a, dict) and _text(a.get("name")) for a in arguments)
            ):
                problems.append(
                    f"{_label(prompt, 'name', f'prompt #{i + 1}')}: arguments must "
                    "be a list of objects with a name"
                )
        for kind, items, key in (
            ("resource", inv.resources, "uri"),
            ("resource template", inv.resource_templates, "uriTemplate"),
        ):
            for i, item in enumerate(items):
                label = _label(item, key, f"{kind} #{i + 1}")
                for field in (key, "name"):
                    if not _text(item.get(field)):
                        problems.append(f"{label}: {field} must be a non-empty string")
        findings = [self.finding(p) for p in problems[:MAX_SHAPE_FINDINGS]]
        if len(problems) > MAX_SHAPE_FINDINGS:
            findings.append(self.finding(f"... and {len(problems) - MAX_SHAPE_FINDINGS} more"))
        return findings


def _text(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _label(item: dict[str, Any], key: str, fallback: str) -> str:
    value = item.get(key)
    return repr(value) if _text(value) else fallback


@register
class UniqueNames(Check):
    """Tool and prompt names are unique.

    Clients call tools and prompts by name. With two tools of the same name the client cannot know
    which one runs; most keep the first or the last and hide the other. Tool names SHOULD be unique
    within a server.
    """

    id = "MCP-CONF-010"
    title = "tool and prompt names are unique"
    suite = "conformance"
    severity = Severity.MEDIUM
    spec_ref = "server/tools#tool-names"

    async def run(self, ctx: Context) -> list[Finding]:
        findings: list[Finding] = []
        for kind, items in (("tool", ctx.inventory.tools), ("prompt", ctx.inventory.prompts)):
            names = [item.get("name") for item in items if _text(item.get("name"))]
            duplicates = sorted({str(n) for n in names if names.count(n) > 1})
            if duplicates:
                findings.append(self.finding(f"duplicate {kind} names: {', '.join(duplicates)}"))
        return findings


@register
class InvalidCursor(Check):
    """An invalid pagination cursor is refused with error -32602.

    Cursors are opaque tokens the server hands out. When a client sends one the server does not
    recognise (stale, corrupted, from another server), the server SHOULD answer -32602 (Invalid
    params). Silently returning the first page again makes clients loop or show duplicates.
    """

    id = "MCP-CONF-012"
    title = "invalid cursor is refused with -32602"
    suite = "conformance"
    severity = Severity.MEDIUM
    spec_ref = "server/utilities/pagination#implementation-guidelines"

    async def run(self, ctx: Context) -> list[Finding]:
        capabilities = ctx.session.negotiation.capabilities
        method = next(
            (
                m
                for cap, m in (
                    ("tools", "tools/list"),
                    ("prompts", "prompts/list"),
                    ("resources", "resources/list"),
                )
                if cap in capabilities
            ),
            None,
        )
        if method is None:
            raise NotApplicable("the server lists no tools, prompts or resources")
        reply = await ctx.session.probe(method, {"cursor": INVALID_CURSOR})
        code = code_of(reply)
        if code == -32602:
            return []
        if code is None:
            return [self.finding(f"{method} accepted the invalid cursor {INVALID_CURSOR!r}")]
        return [self.finding(f"{method} refused an invalid cursor with {code}, expected -32602")]


@register
class MissingResource(Check):
    """Reading a resource that does not exist is an error, never empty contents.

    The server MUST answer -32602 (servers before 2026-07-28 used -32002, accepted for them). It
    MUST NOT return an empty ``contents`` list: that would mean "it exists but is empty", and a
    client would act on a resource that is not there.
    """

    id = "MCP-CONF-013"
    title = "missing resource is an error, not empty contents"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "server/resources#error-handling"

    async def run(self, ctx: Context) -> list[Finding]:
        if "resources" not in ctx.session.negotiation.capabilities:
            raise NotApplicable("the server has no resources")
        reply = await ctx.session.probe("resources/read", {"uri": MISSING_URI})
        code = code_of(reply)
        allowed = {-32602} if ctx.session.era is Era.MODERN else {-32602, -32002}
        if code in allowed:
            return []
        if code is not None:
            expected = " or ".join(str(c) for c in sorted(allowed, reverse=True))
            return [self.finding(f"a missing resource gave error {code}, expected {expected}")]
        contents = reply.result.get("contents") if isinstance(reply.result, dict) else None
        if contents == []:
            return [self.finding("a missing resource returned empty contents instead of an error")]
        return [
            self.finding(
                "a missing resource was answered without an error", evidence=reply.raw[:300]
            )
        ]


@register
class MissingPrompt(Check):
    """Asking for a prompt that does not exist is answered with error -32602.

    Servers SHOULD answer -32602 (Invalid params) for an unknown prompt name. An empty prompt
    instead would be sent to the model as if it were real.
    """

    id = "MCP-CONF-014"
    title = "unknown prompt is refused with -32602"
    suite = "conformance"
    severity = Severity.MEDIUM
    spec_ref = "server/prompts#error-handling"

    async def run(self, ctx: Context) -> list[Finding]:
        if "prompts" not in ctx.session.negotiation.capabilities:
            raise NotApplicable("the server has no prompts")
        reply = await ctx.session.probe("prompts/get", {"name": MISSING_PROMPT})
        code = code_of(reply)
        if code == -32602:
            return []
        if code is None:
            return [
                self.finding(
                    "an unknown prompt was answered without an error", evidence=reply.raw[:300]
                )
            ]
        return [self.finding(f"an unknown prompt gave error {code}, expected -32602")]


@register
class InitializeResult(Check):
    """The ``initialize`` result names the version, the capabilities and the server.

    For 2025-11-25 and earlier, ``initialize`` opens the session. Its result MUST carry the
    ``protocolVersion`` the server chose, its ``capabilities`` and ``serverInfo`` with a ``name``
    and a ``version``. Clients decide what to call, and show users what they connected to, from
    this result.
    """

    id = "MCP-CONF-005"
    title = "initialize result is complete"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "2025-11-25 basic/lifecycle#initialization; schema InitializeResult"
    eras = frozenset({Era.LEGACY})

    async def run(self, ctx: Context) -> list[Finding]:
        result = ctx.session.negotiation.initialize_result or {}
        findings: list[Finding] = []
        if not _text(result.get("protocolVersion")):
            findings.append(self.finding("protocolVersion must be a non-empty string"))
        if not isinstance(result.get("capabilities"), dict):
            findings.append(self.finding("capabilities must be an object"))
        info = result.get("serverInfo")
        if not isinstance(info, dict):
            findings.append(self.finding("serverInfo is missing"))
        else:
            for key in ("name", "version"):
                if not _text(info.get(key)):
                    findings.append(self.finding(f"serverInfo.{key} must be a non-empty string"))
        return findings


@register
class PingAnswered(Check):
    """``ping`` is answered with an empty result.

    In 2025-11-25 and earlier, either side may send ``ping`` to check the other is alive, and the
    receiver MUST answer promptly with an empty result. Clients and gateways use it as a health
    check; a server that errors on ping looks dead. (2026-07-28 removed ``ping``.)
    """

    id = "MCP-CONF-006"
    title = "ping is answered with an empty result"
    suite = "conformance"
    severity = Severity.HIGH
    spec_ref = "2025-11-25 basic/utilities/ping"
    eras = frozenset({Era.LEGACY})

    async def run(self, ctx: Context) -> list[Finding]:
        reply = await ctx.session.probe("ping")
        if error_of(reply) is not None:
            return [self.finding(f"ping gave error {code_of(reply)}", evidence=reply.raw[:300])]
        if not isinstance(reply.result, dict) or {k for k in reply.result if k != "_meta"}:
            return [self.finding("ping must return an empty object", evidence=reply.raw[:300])]
        return []
