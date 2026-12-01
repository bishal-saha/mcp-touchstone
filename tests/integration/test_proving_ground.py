"""Run mcp-touchstone against every proving-ground server and compare with the expectations."""

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from mcp_touchstone.checks import Status
from mcp_touchstone.report import RunFailed, Target, run_target

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

ROOT = Path(__file__).resolve().parents[2] / "proving-ground"
EXPECTED: dict[str, Any] = yaml.safe_load((ROOT / "expected-findings.yaml").read_text())["servers"]


def test_every_server_has_an_expectation() -> None:
    servers = {p.stem for p in (ROOT / "servers").glob("*.py") if not p.stem.startswith("_")}
    assert servers == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
async def test_server_matches_expectation(name: str) -> None:
    expected = EXPECTED[name]
    target = Target(command=[sys.executable, str(ROOT / "servers" / f"{name}.py")])
    if expected["era"] == "negotiation_error":
        with pytest.raises(RunFailed):
            await run_target(target, timeout=1)
        return
    report = await run_target(target, timeout=5)
    assert report.negotiation.era.value == expected["era"]
    failing = {o.check_id for o in report.outcomes if o.status is Status.FAILED}
    errors = [o for o in report.outcomes if o.status is Status.ERROR]
    assert failing == set(expected["failing"])
    assert errors == []
    assert "tools/call" not in report.calls  # safe by default
