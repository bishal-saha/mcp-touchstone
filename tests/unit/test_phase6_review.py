"""p6-s09: fixes from the phase-6 review, one test each."""

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mcp_touchstone.checks import Finding, Severity
from mcp_touchstone.cli.main import app, resolve
from mcp_touchstone.config import Config, ConfigError, Ignore, load_config
from mcp_touchstone.report import apply_ignores
from mcp_touchstone.report.fingerprint import fingerprint
from mcp_touchstone.report.junit import render_junit
from mcp_touchstone.report.sarif import to_sarif
from tests.reports import sample_report

ROOT = Path(__file__).resolve().parents[2]
LEAKY = [sys.executable, str(ROOT / "proving-ground" / "servers" / "leaks_paths_in_error.py")]
runner = CliRunner()


def test_sarif_leaves_the_category_to_upload_sarif() -> None:
    run = to_sarif(sample_report())["runs"][0]
    assert "automationDetails" not in run  # else the Action's category input is ignored
    notification = run["invocations"][0]["toolExecutionNotifications"][0]
    assert notification["associatedRule"] == {"id": "MCP-ROB-002"}


def test_json_stdout_stays_json_with_baseline_messages(tmp_path: Path) -> None:
    baseline = tmp_path / "b.json"
    args = ["run", "--no-config", "--suite", "security", "--format", "json"]
    result = runner.invoke(app, [*args, "--write-baseline", str(baseline), "--", *LEAKY])
    json.loads(result.stdout)  # "Wrote N finding(s)" went to stderr
    assert "Wrote" in result.stderr


def test_digits_inside_quoted_names_count() -> None:
    v1 = Finding("MCP-SEC-001", Severity.HIGH, "tool 'fetch_v1' description: x on port 8000")
    v2 = Finding("MCP-SEC-001", Severity.HIGH, "tool 'fetch_v2' description: x on port 8000")
    port = Finding("MCP-SEC-001", Severity.HIGH, "tool 'fetch_v1' description: x on port 9999")
    assert fingerprint(v1) != fingerprint(v2)
    assert fingerprint(v1) == fingerprint(port)


def test_config_paths_are_relative_to_the_config_file(tmp_path: Path) -> None:
    folder = tmp_path / "sub"
    folder.mkdir()
    path = folder / "mcp-touchstone.toml"
    path.write_text(
        '[run]\nbaseline = "b.json"\npins = "p.json"\nreports = { sarif = "out/r.sarif" }\n'
    )
    run = load_config(path, environ={}).run
    assert run["baseline"] == str(folder / "b.json") and run["pins"] == str(folder / "p.json")
    assert run["reports"] == {"sarif": str(folder / "out" / "r.sarif")}


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("timeout = 0", "timeout must be at least"),
        ("fuzz_budget = -1", "fuzz_budget must be at least"),
        ("judge_budget_usd = -0.5", "judge_budget_usd must be at least"),
        ("headers = { Authorization = 'Bearer sk-live-xyz ${EMPTY}' }", "ENV_VAR"),
        ("headers = { 'Bad Name' = '${T}' }", "not a valid header name"),
    ],
)
def test_config_limits(tmp_path: Path, text: str, error: str) -> None:
    path = tmp_path / "c.toml"
    path.write_text(f"[run]\n{text}\n")
    with pytest.raises(ConfigError, match=error):
        load_config(path, environ={"EMPTY": "", "T": "x"})


def test_header_values_may_not_smuggle_control_characters(tmp_path: Path) -> None:
    path = tmp_path / "c.toml"
    path.write_text("[run]\nheaders = { X-Key = '${T}' }\n")
    with pytest.raises(ConfigError, match="control character"):
        load_config(path, environ={"T": "ok\r\nX-Evil: 1"})


def test_header_names_merge_case_insensitively() -> None:
    config = Config(run={"headers": {"Authorization": "Bearer file"}})
    settings = resolve({"headers": {"authorization": "Bearer cli"}}, config)
    assert settings["headers"] == {"authorization": "Bearer cli"}


def test_config_and_no_config_contradict(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", "--no-config", "--config", "x.toml", "--", *LEAKY])
    assert result.exit_code == 2 and "contradict" in result.output


def test_junit_marks_accepted_findings_inside_a_failure() -> None:
    report = sample_report()
    report.outcomes[2].findings.append(Finding("MCP-SEC-005", Severity.LOW, "an internal path", ""))
    apply_ignores(report, [Ignore("MCP-SEC-005", "known", "internal path")])
    xml = render_junit(report)
    assert "(accepted, config: known)" in xml


def test_config_errors_keep_their_brackets(tmp_path: Path) -> None:
    # Rich would read "[run]" as a style tag and drop it from the message.
    path = tmp_path / "c.toml"
    path.write_text('[run]\nfail_om = "high"\n')
    result = runner.invoke(app, ["run", "--config", str(path), "--", *LEAKY])
    assert result.exit_code == 2 and "[run] has unknown key(s): fail_om" in result.output
