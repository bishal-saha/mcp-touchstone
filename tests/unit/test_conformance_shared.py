"""p2-s03: edge cases of the checks that apply to both eras."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.conformance import (
    ListItemShapes,
    MissingResource,
    UniqueNames,
    UnknownMethod,
)
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session
from tests.fakes import FakeConnection, err, ok

pytestmark = pytest.mark.anyio


def ctx(
    script: dict[str, Any] | None = None,
    *,
    era: Era = Era.MODERN,
    kind: str = "stdio",
    capabilities: dict[str, Any] | None = None,
    inventory: Inventory | None = None,
) -> Context:
    conn = FakeConnection(script or {}, kind=kind)  # type: ignore[arg-type]
    version = "2026-07-28" if era is Era.MODERN else "2025-11-25"
    negotiation = Negotiation(era=era, version=version, capabilities=capabilities or {})
    return Context(
        session=Session(conn, negotiation, timeout=5), inventory=inventory or Inventory()
    )


async def one(context: Context, check: type) -> Any:
    [outcome] = await run_checks(context, [check])
    return outcome


async def test_unknown_method_over_modern_http_needs_404() -> None:
    script = {"mcp-touchstone/no-such-method": err(-32601, status=400)}
    outcome = await one(ctx(script, kind="http"), UnknownMethod)
    assert [f.message for f in outcome.findings] == ["HTTP status was 400, expected 404"]


async def test_unknown_method_over_legacy_http_status_is_not_checked() -> None:
    script = {"mcp-touchstone/no-such-method": err(-32601, status=200)}
    outcome = await one(ctx(script, kind="http", era=Era.LEGACY), UnknownMethod)
    assert outcome.status is Status.PASSED


async def test_legacy_servers_may_use_32002_for_missing_resources() -> None:
    script = {"resources/read": err(-32002)}
    legacy = await one(ctx(script, era=Era.LEGACY, capabilities={"resources": {}}), MissingResource)
    modern = await one(ctx(script, capabilities={"resources": {}}), MissingResource)
    assert legacy.status is Status.PASSED
    assert modern.findings[0].message == "a missing resource gave error -32002, expected -32602"


async def test_missing_resource_with_content_is_reported() -> None:
    script = {"resources/read": ok({"contents": [{"uri": "x", "text": "?"}]})}
    outcome = await one(ctx(script, capabilities={"resources": {}}), MissingResource)
    assert outcome.findings[0].message == "a missing resource was answered without an error"


async def test_shape_findings_are_capped() -> None:
    tools = [{"name": f"t{i}", "inputSchema": None} for i in range(8)]
    outcome = await one(ctx(inventory=Inventory(tools=tools)), ListItemShapes)
    assert len(outcome.findings) == 6
    assert outcome.findings[-1].message == "... and 3 more"


async def test_prompt_arguments_must_have_names() -> None:
    inventory = Inventory(prompts=[{"name": "p", "arguments": [{"required": True}]}])
    outcome = await one(ctx(inventory=inventory), ListItemShapes)
    assert "arguments must be a list of objects with a name" in outcome.findings[0].message


async def test_duplicate_prompts_are_reported() -> None:
    inventory = Inventory(prompts=[{"name": "a"}, {"name": "a"}, {"name": "b"}])
    outcome = await one(ctx(inventory=inventory), UniqueNames)
    assert [f.message for f in outcome.findings] == ["duplicate prompt names: a"]
