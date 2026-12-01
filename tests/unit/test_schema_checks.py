"""Phase 3: tool-schema quality checks (static: they read the inventory, send nothing)."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Severity, Status, run_checks
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.schemas import dialect_problem, walk
from mcp_touchstone.session import Negotiation, Session
from tests.fakes import FakeConnection

pytestmark = pytest.mark.anyio


def ctx(tools: list[Any], era: Era = Era.MODERN) -> Context:
    version = "2026-07-28" if era is Era.MODERN else "2025-11-25"
    n = Negotiation(era=era, version=version, capabilities={"tools": {}})
    return Context(
        session=Session(FakeConnection(), n, timeout=5), inventory=Inventory(tools=tools)
    )


def tool(name: str = "get_weather", **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": name,
        "description": "Current weather for one city.",
        "inputSchema": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
        "annotations": {"readOnlyHint": True},
    }
    return {**base, **fields}


async def outcome(check_id: str, tools: list[Any], era: Era = Era.MODERN) -> Any:
    from mcp_touchstone.checks import REGISTRY, all_checks

    all_checks()
    [result] = await run_checks(ctx(tools, era), [REGISTRY[check_id]])
    return result


# -- helpers ---------------------------------------------------------------------------------------


def test_dialects() -> None:
    assert dialect_problem({"type": "object"}) is None
    assert dialect_problem({"$schema": "http://json-schema.org/draft-07/schema#"}) is None
    assert dialect_problem({"$schema": "https://example.com/mine"}) == (
        "unknown dialect: 'https://example.com/mine'"
    )
    problem = dialect_problem({"type": "object", "properties": {"a": {"minimum": "x"}}})
    assert problem is not None and "properties/a/minimum" in problem


def test_deeply_nested_schema_does_not_crash() -> None:
    schema: dict[str, Any] = {"type": "object"}
    node = schema
    for _ in range(5000):
        node["not"] = {}
        node = node["not"]
    assert isinstance(dialect_problem(schema), (str, type(None)))
    assert sum(1 for _ in walk(schema)) <= 70  # walk stops at MAX_DEPTH


def test_walk_marks_static_reachability() -> None:
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "object", "properties": {"b": {"type": "string"}}},
            "c": {"type": "array", "items": {"type": "string"}},
        },
        "oneOf": [{"properties": {"d": {"type": "string"}}}],
    }
    static = {path: reachable for path, _, reachable in walk(schema)}
    assert static["/properties/a/properties/b"] is True
    assert static["/properties/c/items"] is False
    assert static["/oneOf/0/properties/d"] is False


# -- p3-s01 ----------------------------------------------------------------------------------------


async def test_schm_001() -> None:
    assert (await outcome("MCP-SCHM-001", [tool()])).status is Status.PASSED
    bad = tool(inputSchema={"type": "array"})
    assert "'array'" in (await outcome("MCP-SCHM-001", [bad])).findings[0].message


async def test_schm_001_skips_without_tools() -> None:
    assert (await outcome("MCP-SCHM-001", [])).status is Status.SKIPPED


async def test_schm_002_unknown_dialect_is_info() -> None:
    schema = {"$schema": "https://example.com/mine", "type": "object"}
    [finding] = (await outcome("MCP-SCHM-002", [tool(inputSchema=schema)])).findings
    assert finding.severity is Severity.INFO


async def test_schm_002_checks_output_schema() -> None:
    bad = tool(outputSchema={"type": "objekt"})
    [finding] = (await outcome("MCP-SCHM-002", [bad])).findings
    assert "outputSchema" in finding.message


async def test_schm_013_both_directions() -> None:
    schema = {
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "City (required)."},
            "unit": {"type": "string", "description": "c or f"},
        },
        "required": ["unit", "country"],
    }
    findings = (await outcome("MCP-SCHM-013", [tool(inputSchema=schema)])).findings
    assert [(f.severity, f.message.split(": ")[1]) for f in findings] == [
        (Severity.LOW, "required parameter 'country' is not in properties"),
        (Severity.LOW, "parameter 'city' says it is required but is not in required"),
    ]


# -- p3-s02 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "ok"),
    [
        ("getUser", True),
        ("admin.tools.list", True),
        ("DATA_EXPORT_v2", True),
        ("get user", False),
        ("café", False),
        ("x" * 129, False),
        ("x" * 128, True),
    ],
)
async def test_schm_003_name_format(name: str, ok: bool) -> None:
    result = await outcome("MCP-SCHM-003", [tool(name)])
    assert (result.status is Status.PASSED) is ok


async def test_schm_009_thresholds() -> None:
    small = await outcome("MCP-SCHM-009", [tool()])
    assert small.status is Status.PASSED
    big = await outcome("MCP-SCHM-009", [tool(description="x" * 40_000)])
    assert big.findings[0].severity is Severity.LOW
    huge = await outcome("MCP-SCHM-009", [tool(description="x" * 90_000)])
    assert huge.findings[0].severity is Severity.MEDIUM
    assert "largest: 'get_weather' ~" in huge.findings[0].evidence


@pytest.mark.parametrize(
    ("count", "severity"), [(40, None), (41, Severity.LOW), (101, Severity.MEDIUM)]
)
async def test_schm_010_thresholds(count: int, severity: Severity | None) -> None:
    result = await outcome("MCP-SCHM-010", [tool(f"t{i}") for i in range(count)])
    assert (result.findings[0].severity if result.findings else None) is severity


async def test_schm_011_near_duplicates_but_not_numbered_tools() -> None:
    clash = await outcome("MCP-SCHM-011", [tool("get_user"), tool("getUser"), tool("get-user")])
    assert clash.findings[0].message.endswith("get-user, getUser, get_user")
    numbered = await outcome("MCP-SCHM-011", [tool("step_1"), tool("step_2")])
    assert numbered.status is Status.PASSED


# -- p3-s03 ----------------------------------------------------------------------------------------


async def test_schm_008_levels() -> None:
    findings = (
        await outcome(
            "MCP-SCHM-008",
            [
                tool("a", description=None),
                tool("b", description="Gets b."),
                tool("get_weather", description="get-weather"),
                tool(
                    "c",
                    inputSchema={
                        "type": "object",
                        "properties": {"x": {"type": "string"}},
                        "required": ["x"],
                    },
                ),
            ],
        )
    ).findings
    assert [(f.severity, f.message.split(": ", 1)[0]) for f in findings] == [
        (Severity.MEDIUM, "'a'"),
        (Severity.LOW, "'b'"),
        (Severity.LOW, "'get_weather'"),
        (Severity.LOW, "'c'"),
    ]


@pytest.mark.parametrize(
    ("description", "choices"),
    [
        ("Either 'celsius' or 'fahrenheit'.", ["celsius", "fahrenheit"]),
        ('One of "asc", "desc".', ["asc", "desc"]),
        ("Sort order (asc|desc).", ["asc", "desc"]),
        ("`low`, `medium` or `high`", ["low", "medium", "high"]),
        ("The city name, e.g. 'Pune'.", []),
        ("A 'quoted' word and another 'one' without a choice word.", []),
    ],
)
def test_listed_choices(description: str, choices: list[str]) -> None:
    from mcp_touchstone.checks.schema import listed_choices

    assert listed_choices(description) == choices


async def test_schm_012_ignores_parameters_with_enum_or_other_types() -> None:
    schema = {
        "type": "object",
        "properties": {
            "unit": {"type": "string", "enum": ["c", "f"], "description": "Either 'c' or 'f'."},
            "n": {"type": "integer", "description": "Either '1' or '2'."},
        },
    }
    assert (await outcome("MCP-SCHM-012", [tool(inputSchema=schema)])).status is Status.PASSED


# -- p3-s04 ----------------------------------------------------------------------------------------


async def test_schm_006_levels() -> None:
    findings = (
        await outcome(
            "MCP-SCHM-006",
            [
                tool("a", annotations=None),
                tool("b", annotations={"title": "B"}),
                tool("c", annotations={"readOnlyHint": "yes"}),
                tool("d", annotations={"readOnlyHint": True, "destructiveHint": True}),
                tool("e", annotations={"readOnlyHint": False, "destructiveHint": True}),
            ],
        )
    ).findings
    assert [(f.severity, f.message) for f in findings] == [
        (Severity.MEDIUM, "'c': readOnlyHint must be true or false, got 'yes'"),
        (Severity.MEDIUM, "'d': marked both read-only and destructive"),
        (Severity.LOW, "2 tool(s) do not say whether they change data (no readOnlyHint): 'a', 'b'"),
    ]


async def test_schm_007_presence_only_branches_are_fine() -> None:
    schema = {
        "type": "object",
        "properties": {"city": {"type": "string"}, "zip": {"type": "string"}},
        "oneOf": [{"required": ["city"]}, {"required": ["zip"]}],
    }
    assert (await outcome("MCP-SCHM-007", [tool(inputSchema=schema)])).status is Status.PASSED
    typed = {"type": "object", "anyOf": [{"type": "object", "required": ["x"]}]}
    assert (await outcome("MCP-SCHM-007", [tool(inputSchema=typed)])).status is Status.FAILED


# -- p3-s05 ----------------------------------------------------------------------------------------


def with_headers(**properties: Any) -> dict[str, Any]:
    return tool(inputSchema={"type": "object", "properties": properties})


async def test_schm_004_rules() -> None:
    findings = (
        await outcome(
            "MCP-SCHM-004",
            [
                with_headers(
                    a={"type": "string", "x-mcp-header": "Region"},
                    b={"type": "string", "x-mcp-header": "region"},
                    c={"type": "number", "x-mcp-header": "Score"},
                    d={"type": "string", "x-mcp-header": ""},
                    e={
                        "type": "object",
                        "properties": {"f": {"type": "boolean", "x-mcp-header": "Flag"}},
                    },
                )
            ],
        )
    ).findings
    messages = [f.message for f in findings]
    assert any("repeats 'Region'" in m for m in messages)
    assert any("type 'number'" in m for m in messages)
    assert any("'' is not a valid header name token" in m for m in messages)
    assert not any("/properties/e/properties/f" in m for m in messages)  # nested properties: fine


async def test_schm_004_unreachable() -> None:
    schema = {"type": "object", "$defs": {"x": {"type": "string", "x-mcp-header": "X"}}}
    [finding] = (await outcome("MCP-SCHM-004", [tool(inputSchema=schema)])).findings
    assert "reachable through properties only" in finding.message


async def test_schm_004_and_005_skip_without_headers_and_on_legacy() -> None:
    assert (await outcome("MCP-SCHM-004", [tool()])).status is Status.SKIPPED
    legacy = await outcome(
        "MCP-SCHM-005", [with_headers(t={"type": "string", "x-mcp-header": "Token"})], Era.LEGACY
    )
    assert legacy.status is Status.SKIPPED


async def test_schm_005_sensitive_names() -> None:
    result = await outcome(
        "MCP-SCHM-005",
        [
            with_headers(
                city={"type": "string", "x-mcp-header": "City"},
                password={"type": "string", "x-mcp-header": "Pw"},
                x={"type": "string", "x-mcp-header": "Auth-Token"},
            )
        ],
    )
    assert len(result.findings) == 2


# -- p3-s07: review fixes --------------------------------------------------------------------------


def test_non_string_schema_uri_is_a_problem_not_a_crash() -> None:
    assert dialect_problem({"type": "object", "$schema": 5}) == "$schema must be a string, got 5"


@pytest.mark.parametrize(
    "older",
    [
        # draft-07 tuple validation: "items" as a list (2020-12 uses prefixItems)
        {"type": "object", "properties": {"p": {"type": "array", "items": [{"type": "number"}]}}},
        # draft-04 boolean exclusiveMinimum (Pydantic v1 era)
        {
            "type": "object",
            "properties": {"n": {"type": "number", "exclusiveMinimum": True, "minimum": 0}},
        },
    ],
)
def test_old_servers_may_use_older_dialects_without_saying_so(older: dict[str, Any]) -> None:
    assert dialect_problem(older) is not None
    assert dialect_problem(older, legacy_default=True) is None


async def test_schm_002_on_a_2025_06_18_server_accepts_draft_07() -> None:
    draft7 = tool(
        inputSchema={
            "type": "object",
            "properties": {
                "n": {"type": "number", "exclusiveMinimum": True, "minimum": 0, "description": "n"}
            },
        }
    )
    n = Negotiation(era=Era.LEGACY, version="2025-06-18", capabilities={"tools": {}})
    context = Context(
        session=Session(FakeConnection(), n, timeout=5), inventory=Inventory(tools=[draft7])
    )
    from mcp_touchstone.checks.schema import SchemasValid

    [result] = await run_checks(context, [SchemasValid])
    assert result.status is Status.PASSED


def test_walk_follows_every_subschema_keyword() -> None:
    schema = {
        "type": "object",
        "patternProperties": {"^a": {"x-mcp-header": "A"}},
        "contains": {"x-mcp-header": "B"},
        "enum": [{"x-mcp-header": "not a schema"}],
    }
    found = {path for path, sub, _ in walk(schema) if "x-mcp-header" in sub}
    assert found == {"/patternProperties/^a", "/contains"}


@pytest.mark.parametrize(
    "description",
    [
        "Optional. Not required; defaults to 10.",
        "Required only when mode is 'x'.",
        "Not mandatory.",
    ],
)
async def test_schm_013_hedged_descriptions_are_not_flagged(description: str) -> None:
    schema = {
        "type": "object",
        "properties": {"n": {"type": "integer", "description": description}},
    }
    assert (await outcome("MCP-SCHM-013", [tool(inputSchema=schema)])).status is Status.PASSED


async def test_schm_013_boolean_and_pattern_properties() -> None:
    boolean = {"type": "object", "properties": {"a": True}, "required": ["a"]}
    pattern = {
        "type": "object",
        "properties": {},
        "patternProperties": {"^x": {}},
        "required": ["x1"],
    }
    for schema in (boolean, pattern):
        assert (await outcome("MCP-SCHM-013", [tool(inputSchema=schema)])).status is Status.PASSED


async def test_schm_013_closed_schema_is_medium() -> None:
    schema = {
        "type": "object",
        "properties": {"a": {"type": "string"}},
        "required": ["b"],
        "additionalProperties": False,
    }
    [finding] = (await outcome("MCP-SCHM-013", [tool(inputSchema=schema)])).findings
    assert finding.severity is Severity.MEDIUM


@pytest.mark.parametrize(
    "sub",
    [
        {"$ref": "#/$defs/Unit", "description": "Either 'c' or 'f'."},
        {"allOf": [{"$ref": "#/$defs/Unit"}], "description": "Either 'c' or 'f'."},
        {"type": "string", "description": "Search text, e.g. 'error' or 'timeout'."},
    ],
)
async def test_schm_012_no_false_positives(sub: dict[str, Any]) -> None:
    schema = {"type": "object", "properties": {"x": sub}}
    assert (await outcome("MCP-SCHM-012", [tool(inputSchema=schema)])).status is Status.PASSED


@pytest.mark.parametrize(
    ("name", "sensitive"),
    [
        ("api_key", True),
        ("apiKey", True),
        ("Auth-Token", True),
        ("session_id", True),
        ("className", False),
        ("author", False),
        ("max_tokens", False),
        ("passenger", False),
        ("scorecard", False),
        ("microphone", False),
        ("credit_card", True),
    ],
)
def test_sensitive_names_match_whole_words(name: str, sensitive: bool) -> None:
    from mcp_touchstone.checks.schema import looks_sensitive

    assert looks_sensitive(name) is sensitive


async def test_schm_004_accepts_optional_primitive_type_list() -> None:
    ok_list = with_headers(a={"type": ["string", "null"], "x-mcp-header": "A"})
    assert (await outcome("MCP-SCHM-004", [ok_list])).status is Status.PASSED
    optional = with_headers(
        a={"anyOf": [{"type": "string"}, {"type": "null"}], "x-mcp-header": "A"}
    )
    [finding] = (await outcome("MCP-SCHM-004", [optional])).findings
    assert "Optional or $ref parameter cannot carry a header" in finding.message


async def test_schm_006_destructive_hint_alone_counts_as_marked() -> None:
    marked = tool(annotations={"destructiveHint": True})
    assert (await outcome("MCP-SCHM-006", [marked])).status is Status.PASSED


async def test_schm_007_ref_branches_are_fine() -> None:
    schema = {"type": "object", "oneOf": [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/B"}]}
    assert (await outcome("MCP-SCHM-007", [tool(inputSchema=schema)])).status is Status.PASSED


async def test_schm_003_empty_name() -> None:
    [finding] = (await outcome("MCP-SCHM-003", [tool("")])).findings
    assert finding.message.endswith("the name is empty")
