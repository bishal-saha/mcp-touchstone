"""p2-s04: legacy checks and deprecations."""

from typing import Any

import pytest

from mcp_touchstone.checks import Context, Status, run_checks
from mcp_touchstone.checks.conformance import InitializeResult, PingAnswered
from mcp_touchstone.checks.deprecation import LegacyOnly, LoggingCapability
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session, negotiate
from tests.fakes import FakeConnection, err, ok

pytestmark = pytest.mark.anyio

INIT = {
    "protocolVersion": "2025-11-25",
    "capabilities": {},
    "serverInfo": {"name": "s", "version": "1"},
}


def legacy_ctx(script: dict[str, Any] | None = None, **negotiation: Any) -> Context:
    n = Negotiation(era=Era.LEGACY, version="2025-11-25", **negotiation)
    return Context(
        session=Session(FakeConnection(script or {}), n, timeout=5), inventory=Inventory()
    )


async def one(context: Context, check: type) -> Any:
    [outcome] = await run_checks(context, [check])
    return outcome


async def test_negotiation_records_whether_modern_was_probed() -> None:
    auto = await negotiate(FakeConnection({"initialize": ok(INIT)}))
    forced = await negotiate(FakeConnection({"initialize": ok(INIT)}), profile="legacy")
    assert auto.negotiation.probed_modern
    assert not forced.negotiation.probed_modern


async def test_legacy_only_is_silent_when_legacy_was_forced() -> None:
    assert (await one(legacy_ctx(probed_modern=False), LegacyOnly)).status is Status.SKIPPED
    probed = await one(legacy_ctx(probed_modern=True), LegacyOnly)
    assert probed.status is Status.FAILED
    assert probed.findings[0].severity.label == "info"


@pytest.mark.parametrize(
    ("result", "messages"),
    [
        (INIT, []),
        ({**INIT, "serverInfo": {"name": "s"}}, ["serverInfo.version must be a non-empty string"]),
        (
            {"capabilities": []},
            [
                "protocolVersion must be a non-empty string",
                "capabilities must be an object",
                "serverInfo is missing",
            ],
        ),
    ],
)
async def test_initialize_result_shape(result: dict[str, Any], messages: list[str]) -> None:
    outcome = await one(legacy_ctx(initialize_result=result), InitializeResult)
    assert [f.message for f in outcome.findings] == messages


@pytest.mark.parametrize(
    ("answer", "passed"),
    [(ok({}), True), (ok({"_meta": {}}), True), (ok({"pong": 1}), False), (err(-32601), False)],
)
async def test_ping(answer: Any, passed: bool) -> None:
    outcome = await one(legacy_ctx({"ping": answer}), PingAnswered)
    assert (outcome.status is Status.PASSED) is passed


async def test_logging_capability_is_info() -> None:
    n = Negotiation(era=Era.MODERN, version="2026-07-28", capabilities={"logging": {}})
    context = Context(session=Session(FakeConnection(), n, timeout=5), inventory=Inventory())
    outcome = await one(context, LoggingCapability)
    assert outcome.findings[0].severity.label == "info"
