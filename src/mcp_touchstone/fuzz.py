"""Schema-guided test inputs for tools: a fixed, named catalogue instead of random data.

Every case has a name ("missing required 'city'") so a finding can be reproduced from the report,
and the proving ground can expect exact results. Each case records whether the input really breaks
the tool's ``inputSchema`` (checked with ``jsonschema``), and whether a server that *accepts* it is
at fault: only inputs no reasonable coercion can rescue are judged that way (a missing required
field, ``null``, an object where a scalar belongs, an integer out of range, non-object arguments).
Strings that are huge or full of odd Unicode are valid input: they test only that the server does
not crash, hang or leak a stack trace.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.validators import validator_for

from mcp_touchstone.schemas import required_names, root_properties

WRONG_SCALAR: dict[str, str] = {"mcp-touchstone": "an object where a scalar belongs"}
WRONG_CONTAINER = 12345
HUGE_STRING = "x" * 100_000
ODD_UNICODE = "\u0000 ‮ right-to-left \U0001f600 \ud800 ﻿ end"
MAX_PROPERTIES = 5


@dataclass(frozen=True)
class Case:
    name: str
    arguments: Any
    invalid: bool  # the schema forbids these arguments
    judged: bool  # accepting them is a finding (invalid, and no coercion could rescue them)


def is_valid(schema: dict[str, Any], arguments: Any) -> bool:
    try:
        validator = validator_for(schema, default=Draft202012Validator)
        return bool(validator(schema).is_valid(arguments))
    except Exception:  # a broken schema is MCP-SCHM-002's job; treat input as unknown-valid
        return True


def _value(schema: Any, depth: int = 0) -> Any:
    """A plausible valid value for ``schema`` (best effort; validated afterwards)."""
    if not isinstance(schema, dict) or depth > 8:
        return "mcp-touchstone"
    if "const" in schema:
        return schema["const"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    if kind == "integer" or kind == "number":
        low, high = schema.get("minimum"), schema.get("maximum")
        value = low if isinstance(low, (int, float)) else 1
        return min(value, high) if isinstance(high, (int, float)) else value
    if kind == "boolean":
        return True
    if kind == "array":
        min_items = schema.get("minItems")
        count = min_items if isinstance(min_items, int) else 0
        return [_value(schema.get("items"), depth + 1) for _ in range(min(count, 3))]
    if kind == "object":
        return example(schema, depth + 1)
    text = "mcp-touchstone"
    min_length = schema.get("minLength")
    return text.ljust(min_length, "x") if isinstance(min_length, int) else text


def example(schema: Any, depth: int = 0) -> dict[str, Any]:
    """Arguments with every required parameter filled in."""
    properties = root_properties(schema)
    return {name: _value(properties.get(name), depth) for name in required_names(schema)}


def _scalar(schema: dict[str, Any]) -> bool:
    kind = schema.get("type")
    return kind in ("string", "integer", "number", "boolean")


def mutations(schema: Any) -> list[Case]:
    """The catalogue for one tool, in a stable order."""
    if not isinstance(schema, dict):
        return []
    base = example(schema)
    properties = root_properties(schema)
    names = list(properties)[:MAX_PROPERTIES]
    required = required_names(schema)
    strings = [
        n for n in names if properties[n].get("type") == "string" and "enum" not in properties[n]
    ]
    # Most useful first, so a small budget still covers crashes and validation.
    raw: list[tuple[str, Any, bool]] = [("minimal valid input", base, False)]
    for name in required[:MAX_PROPERTIES]:
        raw.append(
            (f"missing required {name!r}", {k: v for k, v in base.items() if k != name}, True)
        )
    raw.append(("arguments that are a list, not an object", [base], True))
    if strings:
        raw.append(
            (
                f"100,000-character string for {strings[0]!r}",
                {**base, strings[0]: HUGE_STRING},
                False,
            )
        )
        raw.append((f"odd Unicode for {strings[0]!r}", {**base, strings[0]: ODD_UNICODE}, False))
    for name in names:
        wrong = WRONG_SCALAR if _scalar(properties[name]) else WRONG_CONTAINER
        raw.append((f"wrong type for {name!r}", {**base, name: wrong}, True))
    for name in names:
        # Many servers and client SDKs treat null as "not given": judge it only when required.
        raw.append((f"null for {name!r}", {**base, name: None}, name in required))
    for name in [n for n in names if properties[n].get("type") == "integer"][:1]:
        sub = properties[name]
        if isinstance(sub.get("maximum"), int):
            raw.append((f"{name!r} above its maximum", {**base, name: sub["maximum"] + 1}, True))
        if isinstance(sub.get("minimum"), int):
            raw.append((f"{name!r} below its minimum", {**base, name: sub["minimum"] - 1}, True))
        raw.append((f"2**63 for {name!r}", {**base, name: 2**63}, True))
    if schema.get("additionalProperties") is False:
        raw.append(("an undeclared extra parameter", {**base, "mcp_touchstone_extra": 1}, False))

    # If the base input is not valid itself (a $ref or oneOf parameter it could not build), no
    # mutation can be blamed on the server.
    trusted = is_valid(schema, base)
    cases = []
    for name, arguments, judge in raw:
        invalid = not is_valid(schema, arguments)
        # Judge acceptance only when the schema really forbids it (an unconstrained parameter may
        # legitimately accept null or a huge integer).
        cases.append(Case(name, arguments, invalid, judged=judge and invalid and trusted))
    return cases
