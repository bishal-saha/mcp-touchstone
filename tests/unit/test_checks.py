from collections.abc import Iterator
from typing import Any

import pytest

from mcp_touchstone import checks
from mcp_touchstone.checks import (
    Check,
    Context,
    Finding,
    Severity,
    Status,
    all_checks,
    register,
    run_checks,
)
from mcp_touchstone.checks.conformance import DiscoverResultShape
from mcp_touchstone.checks.transport import StdoutOnlyMessages
from mcp_touchstone.inventory import Inventory
from mcp_touchstone.jsonrpc import parse_line
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session
from tests.fakes import FakeConnection

pytestmark = pytest.mark.anyio

GOOD_DISCOVER: dict[str, Any] = {
    "resultType": "complete",
    "ttlMs": 0,
    "cacheScope": "public",
    "supportedVersions": ["2026-07-28"],
    "capabilities": {},
}


def context(
    era: Era = Era.MODERN,
    kind: str = "stdio",
    discover: dict[str, Any] | None = None,
    noise: list[str] | None = None,
) -> Context:
    conn = FakeConnection(kind=kind)  # type: ignore[arg-type]
    conn.stdout_noise = [parse_line(line) for line in noise or []]  # type: ignore[attr-defined]
    version = "2026-07-28" if era is Era.MODERN else "2025-11-25"
    negotiation = Negotiation(era=era, version=version, discover_result=discover)
    return Context(session=Session(conn, negotiation, timeout=5), inventory=Inventory())


@pytest.fixture
def clean_registry() -> Iterator[None]:
    saved = dict(checks.REGISTRY)
    yield
    checks.REGISTRY.clear()
    checks.REGISTRY.update(saved)


def make_check(check_id: str, **attrs: Any) -> type[Check]:
    async def run(self: Check, ctx: Context) -> list[Finding]:
        return []

    namespace: dict[str, Any] = {
        "id": check_id,
        "title": "t",
        "suite": "test",
        "severity": Severity.LOW,
        "spec_ref": "x",
        "run": run,
        **attrs,
    }
    return type("Made", (Check,), namespace)


def test_registry_rejects_duplicates_and_bad_ids(clean_registry: None) -> None:
    register(make_check("MCP-TEST-001"))
    with pytest.raises(ValueError, match="duplicate"):
        register(make_check("MCP-TEST-001"))
    with pytest.raises(ValueError, match="id"):
        register(make_check("mcp-test-1"))


def test_builtin_checks_are_registered_in_id_order() -> None:
    ids = [c.id for c in all_checks()]
    assert ids == sorted(ids)
    assert {"MCP-CONF-001", "MCP-TRAN-001"} <= set(ids)


async def test_runner_skips_by_era_and_transport() -> None:
    outcomes = await run_checks(context(era=Era.LEGACY, kind="http"), all_checks())
    by_id = {o.check_id: o for o in outcomes}
    assert by_id["MCP-CONF-001"].status is Status.SKIPPED
    assert "legacy" in by_id["MCP-CONF-001"].reason
    assert by_id["MCP-TRAN-001"].status is Status.SKIPPED
    assert "http" in by_id["MCP-TRAN-001"].reason


async def test_exception_in_a_check_becomes_error_outcome() -> None:
    class Broken(Check):
        id = "MCP-TEST-002"
        title = "broken"
        suite = "test"
        severity = Severity.LOW
        spec_ref = "x"

        async def run(self, ctx: Context) -> list[Finding]:
            raise KeyError("oops")

    [outcome] = await run_checks(context(), [Broken])
    assert outcome.status is Status.ERROR
    assert "KeyError" in outcome.reason


async def test_stdout_noise_fails_tran_001() -> None:
    ctx = context(noise=["starting up", "x" * 500, "three", "four"])
    [outcome] = await run_checks(ctx, [StdoutOnlyMessages])
    assert outcome.status is Status.FAILED
    [finding] = outcome.findings
    assert finding.severity is Severity.HIGH
    assert finding.message == (
        "the server wrote 4 lines that are not MCP messages to stdout; write logs to stderr"
    )
    assert finding.evidence.count("\n") == 2  # first three lines only
    assert len(finding.evidence.splitlines()[1]) <= 203


async def test_clean_stdout_passes_tran_001() -> None:
    [outcome] = await run_checks(context(), [StdoutOnlyMessages])
    assert outcome.status is Status.PASSED


async def test_complete_discover_passes_conf_001() -> None:
    [outcome] = await run_checks(context(discover=GOOD_DISCOVER), [DiscoverResultShape])
    assert outcome.status is Status.PASSED


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"supportedVersions": []}, "supportedVersions"),
        ({"supportedVersions": ["2099-01-01"]}, "supportedVersions"),
        ({"supportedVersions": [1]}, "supportedVersions"),
        ({"capabilities": None}, "capabilities"),
        ({"resultType": None}, "resultType"),
        ({"resultType": "input_required"}, "resultType"),
        ({"ttlMs": None}, "ttlMs"),
        ({"ttlMs": -1}, "ttlMs"),
        ({"ttlMs": 1.5}, "ttlMs"),
        ({"ttlMs": True}, "ttlMs"),
        ({"cacheScope": "shared"}, "cacheScope"),
    ],
)
async def test_each_broken_field_is_one_finding(change: dict[str, Any], field: str) -> None:
    result = {**GOOD_DISCOVER, **change}
    result = {k: v for k, v in result.items() if v is not None}
    [outcome] = await run_checks(context(discover=result), [DiscoverResultShape])
    assert outcome.status is Status.FAILED
    assert len(outcome.findings) == 1
    assert field in outcome.findings[0].message


async def test_several_broken_fields_give_several_findings() -> None:
    [outcome] = await run_checks(context(discover={"capabilities": {}}), [DiscoverResultShape])
    assert len(outcome.findings) == 4  # supportedVersions, resultType, ttlMs, cacheScope
