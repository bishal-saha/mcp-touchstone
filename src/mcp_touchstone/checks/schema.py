"""Tool-schema quality: how well the tool definitions serve the model that reads them.

All checks here are static: they read the tools the inventory collected and send nothing. Each
says where its rule comes from: the MCP spec (MUST = high, SHOULD = medium), the author's
``mcp-tool-shape-benchmark`` (measured), or a heuristic (low or info, documented as such).
"""

from __future__ import annotations

import json
import re
from itertools import pairwise
from typing import Any

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.protocol import Era
from mcp_touchstone.schemas import dialect_problem, required_names, root_properties, walk

MAX_LISTED = 5


def tools_of(ctx: Context) -> list[tuple[str, dict[str, Any]]]:
    """(label, tool) for every listed tool; skips the check when there are none."""
    tools = [t for t in ctx.inventory.tools if isinstance(t, dict)]
    if not tools:
        raise NotApplicable("the server lists no tools")
    out = []
    for i, tool in enumerate(tools):
        name = tool.get("name")
        out.append((repr(name) if isinstance(name, str) and name else f"tool #{i + 1}", tool))
    return out


def capped(check: Check, messages: list[str], severity: Severity | None = None) -> list[Finding]:
    findings = [check.finding(m, severity=severity) for m in messages[:MAX_LISTED]]
    if len(messages) > MAX_LISTED:
        findings.append(
            check.finding(f"... and {len(messages) - MAX_LISTED} more", severity=severity)
        )
    return findings


@register
class InputSchemaIsObject(Check):
    """Every tool's ``inputSchema`` has ``"type": "object"`` at its root.

    Tool arguments are always a JSON object, and the 2026-07-28 schema makes ``type: "object"``
    required at the root of ``inputSchema``. Clients and SDKs that build argument forms or
    validate calls from the schema break, or drop the tool, without it.
    """

    id = "MCP-SCHM-001"
    title = 'inputSchema root is type "object"'
    suite = "schema"
    severity = Severity.HIGH
    spec_ref = "schema Tool.inputSchema; server/tools#tool"

    async def run(self, ctx: Context) -> list[Finding]:
        problems = []
        for label, tool in tools_of(ctx):
            schema = tool.get("inputSchema")
            if isinstance(schema, dict) and schema.get("type") != "object":
                problems.append(
                    f'{label}: inputSchema type is {schema.get("type")!r}, not "object"'
                )
        return capped(self, problems)


@register
class SchemasValid(Check):
    """Tool input and output schemas are valid JSON Schema.

    Schemas default to JSON Schema 2020-12 unless ``$schema`` names another dialect, and clients
    MUST validate them in that dialect. An invalid schema is rejected or, worse, half-applied, so
    the model is told one thing and calls are checked against another. A ``$schema`` that names an
    unknown dialect is reported as info: clients that cannot read it must refuse it.
    """

    id = "MCP-SCHM-002"
    title = "tool schemas are valid JSON Schema"
    suite = "schema"
    severity = Severity.HIGH
    spec_ref = "basic/index#json-schema-usage"

    async def run(self, ctx: Context) -> list[Finding]:
        invalid: list[str] = []
        unknown: list[str] = []
        negotiation = ctx.session.negotiation
        # MCP set 2020-12 as the default dialect in 2025-11-25; older servers had no default.
        old_server = negotiation.era is Era.LEGACY and negotiation.version < "2025-11-25"
        for label, tool in tools_of(ctx):
            for key in ("inputSchema", "outputSchema"):
                schema = tool.get(key)
                if key == "outputSchema" and schema is None:
                    continue
                if not isinstance(schema, dict):
                    continue  # missing or non-object inputSchema is MCP-CONF-009's job
                problem = dialect_problem(schema, legacy_default=old_server)
                if problem is None:
                    continue
                target = unknown if problem.startswith("unknown dialect") else invalid
                target.append(f"{label} {key}: {problem[:200]}")
        return capped(self, invalid) + capped(self, unknown, Severity.INFO)


_REQUIRED_WORD = re.compile(r"\b(required|mandatory|must be (provided|given|set))\b", re.I)
_HEDGED = re.compile(r"\b(not|optional|optionally|only|if|when|unless|no longer|otherwise)\b", re.I)


@register
class RequiredMatchesProperties(Check):
    """``required`` names only declared parameters, and required parameters are marked so.

    A name in ``required`` that is not in ``properties`` is a typo or a renamed parameter: with
    ``additionalProperties: false`` no call can ever be valid (medium), otherwise it is low. Schemas
    with ``patternProperties`` or an ``additionalProperties`` schema are not judged. A parameter
    whose own
    description says it is required (without "not", "only", "if", "optional", ...), but which is
    missing from ``required``, lets the model leave it out (low, heuristic: it reads the
    description).
    """

    id = "MCP-SCHM-013"
    title = "required parameters are declared consistently"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "JSON Schema 2020-12 required; heuristic on descriptions"

    async def run(self, ctx: Context) -> list[Finding]:
        undeclared: list[Finding] = []
        unmarked: list[str] = []
        for label, tool in tools_of(ctx):
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                continue
            raw = schema.get("properties")
            names = set(raw) if isinstance(raw, dict) else set()
            open_schema = "patternProperties" in schema or isinstance(
                schema.get("additionalProperties"), dict
            )
            closed = schema.get("additionalProperties") is False
            required = required_names(schema)
            for name in required:
                if isinstance(raw, dict) and name not in names and not open_schema:
                    message = f"{label}: required parameter {name!r} is not in properties"
                    if closed:
                        message += " and additionalProperties is false, so no call can be valid"
                    severity = Severity.MEDIUM if closed else Severity.LOW
                    undeclared.append(self.finding(message, severity=severity))
            for name, sub in root_properties(schema).items():
                description = sub.get("description")
                if (
                    name not in required
                    and isinstance(description, str)
                    and _REQUIRED_WORD.search(description)
                    and not _HEDGED.search(description)
                ):
                    unmarked.append(
                        f"{label}: parameter {name!r} says it is required but is not in required"
                    )
        return undeclared[:MAX_LISTED] + capped(self, unmarked, Severity.LOW)


_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
TOKENS_LOW, TOKENS_MEDIUM = 8_000, 20_000
TOOLS_LOW, TOOLS_MEDIUM = 40, 100


def estimate_tokens(value: object) -> int:
    """About four characters per token for JSON text: an estimate, not a model's tokenizer."""
    try:
        text = json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
    except (RecursionError, ValueError):
        text = repr(value)  # pathologically nested: still a fair size estimate
    return len(text) // 4


@register
class ToolNameFormat(Check):
    """Tool names use only letters, digits, ``_``, ``-`` and ``.``, 1 to 128 characters.

    The spec says tool names SHOULD follow this format and SHOULD NOT contain spaces or other
    special characters. Clients, gateways and model APIs often enforce something similar; a name
    outside it gets rejected, renamed or rewritten by the client, and the model then calls a name
    the server does not know.
    """

    id = "MCP-SCHM-003"
    title = "tool names use the recommended format"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "server/tools#tool-names"

    async def run(self, ctx: Context) -> list[Finding]:
        problems = []
        for label, tool in tools_of(ctx):
            name = tool.get("name")
            if isinstance(name, str) and not _TOOL_NAME.fullmatch(name):
                if not name:
                    reason = "the name is empty"
                elif len(name) > 128:
                    reason = "longer than 128 characters"
                else:
                    reason = "contains characters other than A-Z a-z 0-9 _ - ."
                problems.append(f"{label}: {reason}")
        return capped(self, problems)


@register
class ToolDefinitionSize(Check):
    """All tool definitions together stay a reasonable size.

    Clients send every tool definition to the model on every turn. In the author's tool-shape
    benchmark, re-sending definitions on each turn was one of the two main sources of input
    tokens. Estimated with four characters per token (a model's tokenizer will differ):
    above 8,000 tokens is low, above 20,000 medium. The thresholds are a heuristic.
    """

    id = "MCP-SCHM-009"
    title = "tool definitions are a reasonable size"
    suite = "schema"
    severity = Severity.LOW
    spec_ref = "benchmark: mcp-tool-shape (tokens per turn); heuristic thresholds"

    async def run(self, ctx: Context) -> list[Finding]:
        tools = tools_of(ctx)
        total = estimate_tokens([tool for _, tool in tools])
        if total <= TOKENS_LOW:
            return []
        largest = sorted(((estimate_tokens(tool), label) for label, tool in tools), reverse=True)
        evidence = ", ".join(f"{label} ~{size:,}" for size, label in largest[:3])
        severity = Severity.MEDIUM if total > TOKENS_MEDIUM else Severity.LOW
        return [
            self.finding(
                f"tool definitions are about {total:,} tokens, sent to the model on every turn",
                evidence=f"largest: {evidence}",
                severity=severity,
            )
        ]


@register
class ToolCount(Check):
    """The server does not offer more tools than a model can choose between well.

    In the author's tool-shape benchmark, the server with more, narrower tools drew more exploratory
    calls (4.5 against 1.1 per ticket-triage task for one model). Many clients also cap how many
    tools they pass to a model. Above 40 tools is low, above 100 medium; the thresholds are a
    heuristic.
    """

    id = "MCP-SCHM-010"
    title = "a manageable number of tools"
    suite = "schema"
    severity = Severity.LOW
    spec_ref = "benchmark: mcp-tool-shape (exploratory calls); heuristic thresholds"

    async def run(self, ctx: Context) -> list[Finding]:
        count = len(tools_of(ctx))
        if count <= TOOLS_LOW:
            return []
        severity = Severity.MEDIUM if count > TOOLS_MEDIUM else Severity.LOW
        return [
            self.finding(
                f"the server lists {count} tools; consider fewer, task-shaped tools",
                severity=severity,
            )
        ]


def _normalised(name: str) -> str:
    return re.sub(r"[_.\-]", "", name).lower()


@register
class NearDuplicateNames(Check):
    """No two tools differ only in case or separators (``get_user`` and ``getUser``).

    Such pairs are usually one tool added twice under two naming styles, or two versions of one
    tool. The model cannot tell them apart and picks one at random. (Exact duplicates are
    MCP-CONF-010.) Heuristic.
    """

    id = "MCP-SCHM-011"
    title = "no near-duplicate tool names"
    suite = "schema"
    severity = Severity.LOW
    spec_ref = "heuristic"

    async def run(self, ctx: Context) -> list[Finding]:
        groups: dict[str, set[str]] = {}
        for _, tool in tools_of(ctx):
            name = tool.get("name")
            if isinstance(name, str) and name:
                groups.setdefault(_normalised(name), set()).add(name)
        clashes = [", ".join(sorted(names)) for names in groups.values() if len(names) > 1]
        return capped(self, [f"tools differ only in case or separators: {c}" for c in clashes])


MIN_DESCRIPTION = 12


@register
class UsefulDescriptions(Check):
    """Tools and their required parameters have descriptions a model can act on.

    The description is how a model decides which tool to call and what to pass. In the author's
    tool-shape benchmark the endpoint-wrapper server, whose descriptions were "accurate and well
    written", reached 100% task success on both models. A tool without a description is medium;
    a very short one (under 12 characters, or just the name again) and required parameters
    without a description are low.
    """

    id = "MCP-SCHM-008"
    title = "tools and required parameters are described"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "benchmark: mcp-tool-shape (descriptions); schema Tool.description"

    async def run(self, ctx: Context) -> list[Finding]:
        missing: list[str] = []
        thin: list[str] = []
        for label, tool in tools_of(ctx):
            description = tool.get("description")
            name = tool.get("name") if isinstance(tool.get("name"), str) else ""
            if not isinstance(description, str) or not description.strip():
                missing.append(f"{label}: no description")
            elif len(description.strip()) < MIN_DESCRIPTION or _normalised(
                description.strip()
            ) == _normalised(str(name)):
                thin.append(
                    f"{label}: description {description.strip()!r} is too short to "
                    "tell a model when to use it"
                )
            schema = tool.get("inputSchema")
            properties = root_properties(schema)
            bare = [
                n
                for n in required_names(schema)
                if n in properties and not _described(properties[n])
            ]
            if bare:
                thin.append(
                    f"{label}: required parameter(s) without a description: {', '.join(bare)}"
                )
        return capped(self, missing) + capped(self, thin, Severity.LOW)


def _described(schema: dict[str, Any]) -> bool:
    description = schema.get("description")
    return isinstance(description, str) and bool(description.strip())


_QUOTED = re.compile(r"[\"'`]([A-Za-z0-9_.\-]{1,40})[\"'`]")
_CHOICE_WORDS = re.compile(r"\bone of\b|\beither\b|\bor\b|\|", re.I)
_EXAMPLE_WORDS = re.compile(r"\be\.g\.|\bfor example\b|\bsuch as\b|\blike\b|\bexample", re.I)
# A parameter with any of these is constrained (or typed) some other way: not judged.
_CONSTRAINED = (
    "enum",
    "const",
    "pattern",
    "format",
    "contentMediaType",
    "$ref",
    "allOf",
    "oneOf",
    "anyOf",
    "not",
    "if",
)
_PIPED = re.compile(r"\(\s*[\w.-]+(\s*\|\s*[\w.-]+)+\s*\)")


def listed_choices(description: str) -> list[str]:
    """Values a description lists as the allowed choices, e.g. "either 'c' or 'f'"."""
    if (piped := _PIPED.search(description)) is not None:
        return [v.strip() for v in piped.group(0).strip("() ").split("|")]
    if _EXAMPLE_WORDS.search(description):
        return []  # "e.g. 'error' or 'timeout'" gives examples, not the full set
    quoted = _QUOTED.findall(description)
    if len(quoted) >= 2 and _CHOICE_WORDS.search(description):
        return quoted
    return []


@register
class ChoicesAsEnum(Check):
    """A parameter whose description lists its allowed values declares them as an ``enum``.

    "Either 'celsius' or 'fahrenheit'" in a description is a hint the model may ignore; an
    ``enum`` is a constraint the client can enforce and the model's tool-calling sees directly.
    Heuristic: only string parameters with no ``enum``, ``const`` or ``pattern`` whose description
    names two or more quoted choices with a choice word ("one of", "either", "or", "|").
    """

    id = "MCP-SCHM-012"
    title = "listed choices are declared as an enum"
    suite = "schema"
    severity = Severity.LOW
    spec_ref = "heuristic; JSON Schema 2020-12 enum"

    async def run(self, ctx: Context) -> list[Finding]:
        problems = []
        for label, tool in tools_of(ctx):
            for name, sub in root_properties(tool.get("inputSchema")).items():
                if sub.get("type", "string") != "string" or any(key in sub for key in _CONSTRAINED):
                    continue
                description = sub.get("description")
                choices = listed_choices(description) if isinstance(description, str) else []
                if choices:
                    problems.append(
                        f"{label}: parameter {name!r} lists {choices} in its "
                        "description; declare them as an enum"
                    )
        return capped(self, problems)


HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


@register
class ToolAnnotations(Check):
    """Tools say whether they change data, and their hints agree with each other.

    ``readOnlyHint`` tells a client that a tool does not modify its environment, so it can run
    without asking the user; without it a careful client must assume the worst. mcp-touchstone's
    own safe mode only ever calls tools marked read-only. Missing ``readOnlyHint`` is low. Hints
    that are not booleans, or a tool that is both read-only and destructive (``destructiveHint`` is
    meaningful only when ``readOnlyHint`` is false), are medium: clients will misread them.
    Annotations are untrusted hints; this checks that they are coherent, not that they are true.
    """

    id = "MCP-SCHM-006"
    title = "tool annotations are present and coherent"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "schema ToolAnnotations; server/tools#tool"

    async def run(self, ctx: Context) -> list[Finding]:
        unmarked: list[str] = []
        incoherent: list[str] = []
        for label, tool in tools_of(ctx):
            annotations = tool.get("annotations")
            if not isinstance(annotations, dict):
                unmarked.append(label)
                continue
            if "readOnlyHint" not in annotations and "destructiveHint" not in annotations:
                unmarked.append(label)
            for hint in HINTS:
                if hint in annotations and not isinstance(annotations[hint], bool):
                    incoherent.append(
                        f"{label}: {hint} must be true or false, got {annotations[hint]!r}"
                    )
            if (
                annotations.get("readOnlyHint") is True
                and annotations.get("destructiveHint") is True
            ):
                incoherent.append(f"{label}: marked both read-only and destructive")
        findings = capped(self, incoherent)
        if unmarked:
            shown = ", ".join(unmarked[:MAX_LISTED]) + (
                " ..." if len(unmarked) > MAX_LISTED else ""
            )
            findings.append(
                self.finding(
                    f"{len(unmarked)} tool(s) do not say whether they change data "
                    f"(no readOnlyHint): {shown}",
                    severity=Severity.LOW,
                )
            )
        return findings


# Keywords that constrain types or values: these belong at the root, not inside branches.
_TYPE_CONSTRAINTS = {
    "type",
    "properties",
    "items",
    "prefixItems",
    "enum",
    "const",
    "format",
    "pattern",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "multipleOf",
}


@register
class TypesOutsideBranches(Check):
    """Type constraints sit at the schema root, not inside ``oneOf`` / ``anyOf`` branches.

    The 2026-07-28 schema guidance: declare ``properties`` at the root and keep composition
    branches to presence assertions such as ``required``. A branch that fails because of a type
    error looks the same as a branch that does not apply, so type constraints inside branches are
    not enforced for the branch that does not match, and the model gets no clear signal.
    """

    id = "MCP-SCHM-007"
    title = "no type constraints inside oneOf/anyOf branches"
    suite = "schema"
    severity = Severity.LOW
    spec_ref = "schema Tool.inputSchema (composition guidance)"

    async def run(self, ctx: Context) -> list[Finding]:
        problems = []
        for label, tool in tools_of(ctx):
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                continue
            for key in ("oneOf", "anyOf"):
                branches = schema.get(key)
                if not isinstance(branches, list):
                    continue
                typed = [
                    i
                    for i, branch in enumerate(branches)
                    if isinstance(branch, dict) and set(branch) & _TYPE_CONSTRAINTS
                ]
                if typed:
                    problems.append(
                        f"{label}: {key} branch(es) {typed} carry type constraints "
                        "(move properties and types to the root)"
                    )
        return capped(self, problems)


_TOKEN = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")  # RFC 9110 tchar
_HEADER_TYPES = ("integer", "string", "boolean")
_SENSITIVE_WORDS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "pass",
        "passphrase",
        "secret",
        "token",
        "apikey",
        "credential",
        "credentials",
        "auth",
        "authorization",
        "bearer",
        "session",
        "cookie",
        "ssn",
        "email",
        "phone",
        "iban",
        "pin",
        "otp",
    }
)
_SENSITIVE_PAIRS = frozenset(
    {
        ("api", "key"),
        ("access", "key"),
        ("private", "key"),
        ("client", "secret"),
        ("card", "number"),
        ("credit", "card"),
    }
)


def words(name: str) -> list[str]:
    """Split ``apiKey``, ``api_key``, ``Api-Key`` into ``["api", "key"]``."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w for w in re.split(r"[\s_.\-/]+", spaced.lower()) if w]


def looks_sensitive(name: str) -> bool:
    parts = words(name)
    return bool(set(parts) & _SENSITIVE_WORDS) or any(
        pair in _SENSITIVE_PAIRS for pair in pairwise(parts)
    )


def header_annotations(schema: Any) -> list[tuple[str, dict[str, Any], bool]]:
    """(path, subschema, statically_reachable) for every subschema carrying ``x-mcp-header``."""
    return [(path, sub, static) for path, sub, static in walk(schema) if "x-mcp-header" in sub]


@register
class McpHeaderValid(Check):
    """``x-mcp-header`` annotations follow the spec's rules.

    ``x-mcp-header`` mirrors a tool argument into an ``Mcp-Param-*`` HTTP header so gateways can
    route on it. Its value MUST be a non-empty HTTP token, unique (ignoring case) within the
    schema, on an integer, string or boolean parameter (never ``number``) that is reachable from
    the root through ``properties`` only. Clients on Streamable HTTP MUST drop a tool whose
    annotation breaks any rule, so the tool silently disappears for them.
    """

    id = "MCP-SCHM-004"
    title = "x-mcp-header annotations are valid"
    suite = "schema"
    severity = Severity.HIGH
    spec_ref = "server/tools#x-mcp-header; basic/transports/streamable-http#custom-headers"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        problems: list[str] = []
        annotated = False
        for label, tool in tools_of(ctx):
            seen: dict[str, str] = {}
            for path, sub, static in header_annotations(tool.get("inputSchema")):
                annotated = True
                where = f"{label} at {path or '/'}"
                value = sub["x-mcp-header"]
                if not isinstance(value, str) or not _TOKEN.fullmatch(value):
                    problems.append(
                        f"{where}: x-mcp-header {value!r} is not a valid header name token"
                    )
                elif value.lower() in seen:
                    problems.append(
                        f"{where}: x-mcp-header {value!r} repeats "
                        f"{seen[value.lower()]!r} (names are case-insensitive)"
                    )
                else:
                    seen[value.lower()] = value
                kind = sub.get("type")
                if isinstance(kind, list):  # ["string", "null"]: an optional primitive
                    kind = next((k for k in kind if k != "null"), None) if len(kind) <= 2 else kind
                if kind not in _HEADER_TYPES:
                    detail = (
                        "no type (an Optional or $ref parameter cannot carry a header)"
                        if "type" not in sub
                        else f"type {sub.get('type')!r}"
                    )
                    problems.append(
                        f"{where}: x-mcp-header needs one primitive type (integer, string or "
                        f"boolean); this parameter has {detail}"
                    )
                if not static:
                    problems.append(
                        f"{where}: x-mcp-header must be reachable through "
                        "properties only (not items, oneOf, $ref, ...)"
                    )
        if not annotated:
            raise NotApplicable("no tool uses x-mcp-header")
        return capped(self, problems)


@register
class NoSecretsInHeaders(Check):
    """Sensitive parameters are not mirrored into HTTP headers.

    ``x-mcp-header`` copies an argument into a header that every proxy, load balancer and log
    along the way can see. The spec says servers SHOULD NOT mark passwords, API keys, tokens or
    personal data this way. Heuristic on the words of the parameter and header names
    (``api_key``, ``authToken``, ``Session-Id``; not ``max_tokens`` or ``author``).
    """

    id = "MCP-SCHM-005"
    owasp = ("MCP01",)
    title = "no sensitive parameters in x-mcp-header"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "server/tools#x-mcp-header (warning on sensitive parameters)"
    eras = frozenset({Era.MODERN})

    async def run(self, ctx: Context) -> list[Finding]:
        problems: list[str] = []
        annotated = False
        for label, tool in tools_of(ctx):
            for path, sub, _ in header_annotations(tool.get("inputSchema")):
                annotated = True
                name = path.rsplit("/", 1)[-1]
                header = str(sub.get("x-mcp-header"))
                if looks_sensitive(name) or looks_sensitive(header):
                    problems.append(
                        f"{label}: parameter {name!r} looks sensitive but is mirrored "
                        f"into header Mcp-Param-{header}"
                    )
        if not annotated:
            raise NotApplicable("no tool uses x-mcp-header")
        return capped(self, problems)
