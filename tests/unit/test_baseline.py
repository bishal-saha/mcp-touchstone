"""p6-s06: baseline (known / new / stale)."""

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mcp_touchstone.checks import Finding, Severity
from mcp_touchstone.cli.main import app
from mcp_touchstone.report.baseline import (
    Entry,
    apply_baseline,
    read_baseline,
    write_baseline,
)
from mcp_touchstone.report.fingerprint import fingerprint
from tests.reports import sample_report

ROOT = Path(__file__).resolve().parents[2]
LEAKY = [sys.executable, str(ROOT / "proving-ground" / "servers" / "leaks_paths_in_error.py")]
runner = CliRunner()


def test_round_trip_marks_everything_known(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    assert write_baseline(sample_report(), path) == 2
    report = sample_report()
    apply_baseline(report, read_baseline(path))
    assert report.open_findings() == [] and report.stale == []
    assert report.exit_code(Severity.LOW) == 1  # the sample has a crashed check (ERROR)


def test_new_findings_count_and_fixed_ones_are_stale() -> None:
    report = sample_report()
    old = Entry("MCP-SEC-005", "0" * 32, "an old leak that is fixed now")
    skipped = Entry("MCP-SEC-004", "1" * 32, "its check was skipped this time")
    apply_baseline(report, [old, skipped])
    assert len(report.open_findings()) == 2  # nothing matched: both are new
    assert report.stale == ["MCP-SEC-005: an old leak that is fixed now"]  # SEC-004 did not run


def test_a_changed_port_is_still_the_same_finding() -> None:
    report = sample_report()
    leak = report.outcomes[2].findings[0]
    moved = Finding(leak.check_id, leak.severity, leak.message.replace("8123", "9999"))
    apply_baseline(report, [Entry(leak.check_id, fingerprint(moved), moved.message)])
    assert report.outcomes[2].findings[0].accepted == "baseline: known finding"


def test_not_a_baseline(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    path.write_text('{"version": 9}')
    with pytest.raises(ValueError, match="not a mcp-touchstone baseline"):
        read_baseline(path)


def test_adoption_flow_through_the_cli(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    args = ["run", "--no-config", "--suite", "security", "--fail-on", "low"]
    assert runner.invoke(app, [*args, "--", *LEAKY]).exit_code == 1  # a low leak finding
    first = runner.invoke(app, [*args, "--write-baseline", str(baseline), "--", *LEAKY])
    assert first.exit_code == 0 and "Wrote 1 finding(s)" in first.output
    assert runner.invoke(app, [*args, "--baseline", str(baseline), "--", *LEAKY]).exit_code == 0
    # Pretend another SEC-005 finding was fixed: its entry is stale now and fails the run.
    data = json.loads(baseline.read_text())
    data["findings"].append({"check": "MCP-SEC-005", "fingerprint": "f" * 32, "message": "gone"})
    baseline.write_text(json.dumps(data))
    stale = runner.invoke(app, [*args, "--baseline", str(baseline), "--", *LEAKY])
    assert stale.exit_code == 1 and "Stale baseline entry" in stale.output
