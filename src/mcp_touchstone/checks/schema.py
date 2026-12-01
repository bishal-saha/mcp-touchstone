"""Tool-schema quality: how well the tool definitions serve the model that reads them.

All checks here are static: they read the tools the inventory collected and send nothing. Each
says where its rule comes from: the MCP spec (MUST = high, SHOULD = medium), the owner's
``mcp-tool-shape-benchmark`` (measured), or a heuristic (low or info, documented as such).
"""

from __future__ import annotations

import json
import re
from typing import Any

from mcp_touchstone.checks import Check, Context, Finding, NotApplicable, Severity, register
from mcp_touchstone.schemas import dialect_problem, required_names, root_properties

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
        for label, tool in tools_of(ctx):
            for key in ("inputSchema", "outputSchema"):
                schema = tool.get(key)
                if key == "outputSchema" and schema is None:
                    continue
                if not isinstance(schema, dict):
                    continue  # missing or non-object inputSchema is MCP-CONF-009's job
                problem = dialect_problem(schema)
                if problem is None:
                    continue
                target = unknown if problem.startswith("unknown dialect") else invalid
                target.append(f"{label} {key}: {problem[:200]}")
        return capped(self, invalid) + capped(self, unknown, Severity.INFO)


_REQUIRED_WORD = re.compile(r"\b(required|mandatory|must be (provided|given|set))\b", re.I)


@register
class RequiredMatchesProperties(Check):
    """``required`` names only declared parameters, and required parameters are marked so.

    A name in ``required`` that is not in ``properties`` is a typo or a renamed parameter: with
    ``additionalProperties: false`` no call can ever be valid (medium). A parameter whose own
    description says it is required, but which is missing from ``required``, lets the model leave
    it out (low, heuristic: it reads the description).
    """

    id = "MCP-SCHM-013"
    title = "required parameters are declared consistently"
    suite = "schema"
    severity = Severity.MEDIUM
    spec_ref = "JSON Schema 2020-12 required; heuristic on descriptions"

    async def run(self, ctx: Context) -> list[Finding]:
        undeclared: list[str] = []
        unmarked: list[str] = []
        for label, tool in tools_of(ctx):
            schema = tool.get("inputSchema")
            properties = root_properties(schema)
            required = required_names(schema)
            declared = isinstance(schema, dict) and isinstance(schema.get("properties"), dict)
            for name in required:
                if declared and name not in properties:
                    undeclared.append(f"{label}: required parameter {name!r} is not in properties")
            for name, sub in properties.items():
                description = sub.get("description")
                if (
                    name not in required
                    and isinstance(description, str)
                    and _REQUIRED_WORD.search(description)
                ):
                    unmarked.append(
                        f"{label}: parameter {name!r} says it is required but is not in required"
                    )
        return capped(self, undeclared) + capped(self, unmarked, Severity.LOW)


_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
TOKENS_LOW, TOKENS_MEDIUM = 8_000, 20_000
TOOLS_LOW, TOOLS_MEDIUM = 40, 100


def estimate_tokens(value: object) -> int:
    """About four characters per token for JSON text: an estimate, not a model's tokenizer."""
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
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
                reason = (
                    "longer than 128 characters"
                    if len(name) > 128
                    else ("contains characters other than A-Z a-z 0-9 _ - .")
                )
                problems.append(f"{label}: {reason}")
        return capped(self, problems)


@register
class ToolDefinitionSize(Check):
    """All tool definitions together stay a reasonable size.

    Clients send every tool definition to the model on every turn. In the owner's tool-shape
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

    In the owner's tool-shape benchmark, the server with more, narrower tools drew more exploratory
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
