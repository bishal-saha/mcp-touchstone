"""Helpers for reading tool JSON Schemas. Every function is safe on hostile input: schemas come
from the server, so they may be huge, deeply nested, self-referencing or simply wrong."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from jsonschema import Draft4Validator, Draft7Validator, Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.validators import extend, validator_for

MAX_DEPTH = 64  # deeper than any real tool schema; stops runaway recursion
# A distinct class, returned by validator_for only when "$schema" names a dialect it does not know.
_UNKNOWN_DIALECT = extend(Draft202012Validator)  # type: ignore[no-untyped-call]


def dialect_problem(schema: dict[str, Any], *, legacy_default: bool = False) -> str | None:
    """Why ``schema`` is not valid in its dialect, or None.

    Without ``$schema`` the dialect is 2020-12 (MCP 2025-11-25 and later). Servers on older
    versions had no stated default, so with ``legacy_default`` a schema valid as 2020-12,
    draft-07 or draft-04 is accepted. Returns ``"unknown dialect: <uri>"`` for a ``$schema``
    that jsonschema does not know.
    """
    if "$schema" in schema:
        if not isinstance(schema["$schema"], str):
            return f"$schema must be a string, got {schema['$schema']!r}"
        validator = validator_for(schema, default=_UNKNOWN_DIALECT)
        if validator is _UNKNOWN_DIALECT:
            return f"unknown dialect: {schema['$schema']!r}"
        return _check(validator, schema)
    problem = _check(Draft202012Validator, schema)
    if problem is not None and legacy_default:
        if any(_check(older, schema) is None for older in (Draft7Validator, Draft4Validator)):
            return None
    return problem


def _check(validator: Any, schema: dict[str, Any]) -> str | None:
    try:
        validator.check_schema(schema)
    except SchemaError as exc:
        where = "/".join(str(p) for p in exc.path) or "(root)"
        return f"at {where}: {exc.message}"
    except RecursionError:
        return "schema is nested too deeply to check"
    return None


# Keywords whose values are data, not subschemas: never walked.
DATA_KEYWORDS = frozenset(
    {
        "enum",
        "const",
        "default",
        "examples",
        "required",
        "type",
        "$schema",
        "$id",
        "$anchor",
        "$comment",
        "title",
        "description",
        "x-mcp-header",
    }
)


def walk(
    schema: Any, path: str = "", depth: int = 0, *, static: bool = True
) -> Iterator[tuple[str, dict[str, Any], bool]]:
    """Yield ``(path, subschema, statically_reachable)`` for every subschema.

    Every keyword that can hold subschemas is followed (``properties``, ``items``,
    ``patternProperties``, ``$defs``, composition, conditionals, ``contains``, ...). "Statically
    reachable" (spec, Streamable HTTP "Custom Headers"): reached from the root through
    ``properties`` keys only.
    """
    if not isinstance(schema, dict) or depth > MAX_DEPTH:
        return
    yield path, schema, static
    for key, value in schema.items():
        if key in DATA_KEYWORDS:
            continue
        if key == "properties" and isinstance(value, dict):
            for name, sub in value.items():
                yield from walk(sub, f"{path}/properties/{name}", depth + 1, static=static)
        elif isinstance(value, dict):
            if _looks_like_schema_map(key):
                for name, sub in value.items():
                    yield from walk(sub, f"{path}/{key}/{name}", depth + 1, static=False)
            else:
                yield from walk(value, f"{path}/{key}", depth + 1, static=False)
        elif isinstance(value, list):
            for i, sub in enumerate(value):
                yield from walk(sub, f"{path}/{key}/{i}", depth + 1, static=False)


def _looks_like_schema_map(key: str) -> bool:
    """Keywords whose value maps names to subschemas (rather than being one subschema)."""
    return key in ("$defs", "definitions", "patternProperties", "dependentSchemas", "dependencies")


def root_properties(schema: Any) -> dict[str, dict[str, Any]]:
    """The root ``properties`` that are objects (others are ignored)."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return {}
    return {name: sub for name, sub in properties.items() if isinstance(sub, dict)}


def required_names(schema: Any) -> list[str]:
    required = schema.get("required") if isinstance(schema, dict) else None
    return [r for r in required if isinstance(r, str)] if isinstance(required, list) else []
