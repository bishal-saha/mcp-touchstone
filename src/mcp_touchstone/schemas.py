"""Helpers for reading tool JSON Schemas. Every function is safe on hostile input: schemas come
from the server, so they may be huge, deeply nested, self-referencing or simply wrong."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.validators import extend, validator_for

MAX_DEPTH = 64  # deeper than any real tool schema; stops runaway recursion
# A distinct class, returned by validator_for only when "$schema" names a dialect it does not know.
_UNKNOWN_DIALECT = extend(Draft202012Validator)  # type: ignore[no-untyped-call]
COMPOSITION = ("oneOf", "anyOf", "allOf", "not", "if", "then", "else")


def dialect_problem(schema: dict[str, Any]) -> str | None:
    """Why ``schema`` is not valid in its dialect (2020-12 unless ``$schema`` says otherwise).

    Returns ``"unknown dialect: <uri>"`` for a ``$schema`` jsonschema does not know.
    """
    if "$schema" in schema:
        validator = validator_for(schema, default=_UNKNOWN_DIALECT)
        if validator is _UNKNOWN_DIALECT:
            return f"unknown dialect: {schema['$schema']!r}"
    else:
        validator = Draft202012Validator
    try:
        validator.check_schema(schema)
    except SchemaError as exc:
        where = "/".join(str(p) for p in exc.path) or "(root)"
        return f"{exc.message} at {where}"
    except RecursionError:
        return "schema is nested too deeply to check"
    return None


def walk(
    schema: Any, path: str = "", depth: int = 0, *, static: bool = True
) -> Iterator[tuple[str, dict[str, Any], bool]]:
    """Yield ``(path, subschema, statically_reachable)`` for every subschema.

    "Statically reachable" (spec, Streamable HTTP "Custom Headers"): reached from the root through
    ``properties`` keys only, never through arrays, composition, conditionals or ``$ref``.
    """
    if not isinstance(schema, dict) or depth > MAX_DEPTH:
        return
    yield path, schema, static
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for name, sub in properties.items():
            yield from walk(sub, f"{path}/properties/{name}", depth + 1, static=static)
    for key in (
        "items",
        "prefixItems",
        "additionalProperties",
        "$defs",
        "definitions",
        *COMPOSITION,
    ):
        value = schema.get(key)
        children = (
            value
            if isinstance(value, list)
            else (
                value.values()
                if key in ("$defs", "definitions") and isinstance(value, dict)
                else [value]
            )
        )
        for i, sub in enumerate(children):
            yield from walk(sub, f"{path}/{key}/{i}", depth + 1, static=False)


def root_properties(schema: Any) -> dict[str, dict[str, Any]]:
    """The root ``properties`` that are objects (others are ignored)."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return {}
    return {name: sub for name, sub in properties.items() if isinstance(sub, dict)}


def required_names(schema: Any) -> list[str]:
    required = schema.get("required") if isinstance(schema, dict) else None
    return [r for r in required if isinstance(r, str)] if isinstance(required, list) else []
