"""p4-s04: the fuzz catalogue."""

from typing import Any

from mcp_touchstone.fuzz import example, is_valid, mutations

WEATHER: dict[str, Any] = {
    "type": "object",
    "properties": {
        "city": {"type": "string", "minLength": 2},
        "days": {"type": "integer", "minimum": 1, "maximum": 7},
        "unit": {"type": "string", "enum": ["c", "f"]},
    },
    "required": ["city", "days"],
    "additionalProperties": False,
}


def test_example_is_valid() -> None:
    assert example(WEATHER) == {"city": "mcp-touchstone", "days": 1}
    assert is_valid(WEATHER, example(WEATHER))


def test_catalogue_names_are_stable_and_judged_correctly() -> None:
    cases = {c.name: c for c in mutations(WEATHER)}
    assert list(cases)[:3] == [
        "minimal valid input",
        "missing required 'city'",
        "missing required 'days'",
    ]
    assert not cases["minimal valid input"].invalid
    for name in [
        "missing required 'city'",
        "null for 'city'",
        "wrong type for 'days'",
        "'days' above its maximum",
        "'days' below its minimum",
        "2**63 for 'days'",
        "arguments that are a list, not an object",
    ]:
        assert cases[name].invalid and cases[name].judged, name
    for name in ["100,000-character string for 'city'", "odd Unicode for 'city'"]:
        assert not cases[name].judged, name  # valid input: only crash/hang/trace count
    extra = cases["an undeclared extra parameter"]
    assert extra.invalid and not extra.judged  # many SDKs ignore extras on purpose


def test_unconstrained_parameters_are_not_judged() -> None:
    schema = {"type": "object", "properties": {"note": {}}, "required": []}
    cases = {c.name: c for c in mutations(schema)}
    assert not cases["null for 'note'"].judged  # {} accepts null: no finding possible


def test_no_schema_no_cases() -> None:
    assert mutations(None) == []
