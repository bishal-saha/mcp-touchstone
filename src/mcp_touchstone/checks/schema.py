"""Tool-schema quality: how well the tool definitions serve the model that reads them.

All checks here are static: they read the tools the inventory collected and send nothing. Each
says where its rule comes from: the MCP spec (MUST = high, SHOULD = medium), the owner's
``mcp-tool-shape-benchmark`` (measured), or a heuristic (low or info, documented as such).
"""

from __future__ import annotations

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
