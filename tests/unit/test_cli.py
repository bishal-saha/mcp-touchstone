import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mcp_touchstone import __version__
from mcp_touchstone.cli.main import app, parse_headers

runner = CliRunner()
ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"mcp-touchstone {__version__}"


def test_run_needs_exactly_one_target() -> None:
    assert runner.invoke(app, ["run"]).exit_code == 2
    both = runner.invoke(app, ["run", "--url", "http://x/mcp", "--", *ECHO])
    assert both.exit_code == 2
    assert "either" in both.output


def test_run_modern_server_exits_zero() -> None:
    result = runner.invoke(app, ["run", "--timeout", "5", "--", *ECHO])
    assert result.exit_code == 0, result.output
    assert "get_weather" in result.output
    assert "2026-07-28 (modern)" in result.output


def test_run_noisy_server_exits_one() -> None:
    result = runner.invoke(app, ["run", "--", *ECHO, "--noise"])
    assert result.exit_code == 1
    assert "MCP-TRAN-001" in result.output


def test_fail_on_critical_lets_high_findings_pass() -> None:
    result = runner.invoke(app, ["run", "--fail-on", "critical", "--", *ECHO, "--noise"])
    assert result.exit_code == 0


def test_run_legacy_profile() -> None:
    result = runner.invoke(app, ["run", "--profile", "legacy", "--", *ECHO, "--legacy"])
    assert result.exit_code == 0, result.output
    assert "2025-11-25 (legacy)" in result.output


def test_negotiation_failure_exits_two_with_evidence() -> None:
    args = [
        "run",
        "--timeout",
        "0.5",
        "--",
        *ECHO,
        "--silent-on",
        "server/discover",
        "--silent-on",
        "initialize",
    ]
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "no reply" in result.output


def test_missing_command_exits_two() -> None:
    result = runner.invoke(app, ["run", "--", "no-such-command-xyz"])
    assert result.exit_code == 2
    assert "could not start" in result.output


def test_checks_lists_registered_checks() -> None:
    result = runner.invoke(app, ["checks"])
    assert result.exit_code == 0
    assert "MCP-CONF-001" in result.output
    assert "MCP-TRAN-001" in result.output


def test_suite_filter_runs_only_that_suite() -> None:
    result = runner.invoke(app, ["run", "--suite", "schema", "--", *ECHO])
    assert result.exit_code == 0, result.output
    assert "MCP-SCHM-001" in result.output
    assert "MCP-CONF-002" not in result.output


def test_unknown_suite_exits_two() -> None:
    result = runner.invoke(app, ["run", "--suite", "nope", "--", *ECHO])
    assert result.exit_code == 2
    assert "unknown suite(s): nope" in result.output


# p5-s01: --header


def test_parse_headers() -> None:
    assert parse_headers(["Authorization: Bearer a:b", "X-Env:test"]) == {
        "Authorization": "Bearer a:b",
        "X-Env": "test",
    }


@pytest.mark.parametrize("bad", ["NoColon", ": value", "Bad Name: x", "X-Empty:", "X: a\nb"])
def test_parse_headers_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_headers([bad])


def test_header_needs_url() -> None:
    result = runner.invoke(app, ["run", "--header", "X: y", "--", "python", "x.py"])
    assert result.exit_code == 2
    assert "HTTP servers" in result.output


# p6-s01: --format json and --report
def test_format_json_and_report_file(tmp_path: Path) -> None:
    import json

    out = tmp_path / "r.json"
    result = runner.invoke(app, ["run", "--format", "json", "--report", f"json={out}", "--", *ECHO])
    assert json.loads(result.output)["schemaVersion"] == 1
    assert json.loads(out.read_text())["outcomes"]


def test_bad_report_option_exits_2() -> None:
    assert runner.invoke(app, ["run", "--report", "pdf=x", "--", *ECHO]).exit_code == 2
