"""p6-s05: mcp-touchstone.toml, precedence, accepted findings."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mcp_touchstone.checks import Severity
from mcp_touchstone.cli.main import app, resolve
from mcp_touchstone.config import Config, ConfigError, Ignore, find_config, load_config
from mcp_touchstone.report import apply_ignores
from mcp_touchstone.report.junit import render_junit
from mcp_touchstone.report.sarif import to_sarif
from tests.reports import sample_report

ECHO = [sys.executable, str(Path(__file__).parent.parent / "fixtures" / "echo_server.py")]
runner = CliRunner()


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "mcp-touchstone.toml"
    path.write_text(text)
    return path


def test_a_full_config_loads(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        """
[run]
url = "http://127.0.0.1:9/mcp"
fail_on = "medium"
suites = ["security"]
headers = { Authorization = "Bearer ${TOKEN}" }
reports = { sarif = "out.sarif" }

[[ignore]]
check = "MCP-SEC-004"
match = "tool 'read_file'"
reason = "it reads files on purpose"
""",
    )
    config = load_config(path, environ={"TOKEN": "t0k"})
    assert config.run["headers"] == {"Authorization": "Bearer t0k"}
    assert config.ignores == [
        Ignore("MCP-SEC-004", "it reads files on purpose", "tool 'read_file'")
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[run]\nfail_om = 'high'", "unknown key"),
        ("[runn]\n", "unknown section"),
        ("[run]\nfail_on = 'severe'", "fail_on must be"),
        ("[run]\ntimeout = true", "timeout must be"),
        ("[run]\ncommand = 'python x.py'", "command must be a list"),
        ("[run]\ncommand = ['python']\nurl = 'http://x'", "either command or url"),
        ("[run]\nheaders = { Authorization = 'Bearer abc' }", "${ENV_VAR}"),
        ("[run]\nheaders = { Authorization = 'Bearer ${NOPE}' }", "NOPE is not set"),
        ("[[ignore]]\ncheck = 'MCP-SEC-004'", "needs a reason"),
        ("[[ignore]]\ncheck = 'MCP-SEC-004'\nreason = '  '", "needs a reason"),
        ("[[ignore]]\ncheck = 'SEC-4'\nreason = 'x'", "needs check"),
        ("[run\n", "not valid TOML"),
    ],
)
def test_invalid_configs_are_refused(tmp_path: Path, text: str, error: str) -> None:
    with pytest.raises(ConfigError, match=error.replace("$", r"\$").replace("{", r"\{")):
        load_config(write(tmp_path, text), environ={})


def test_find_config(tmp_path: Path) -> None:
    assert find_config(None, tmp_path) is None
    write(tmp_path, "")
    assert find_config(None, tmp_path) == tmp_path / "mcp-touchstone.toml"
    assert find_config(Path("other.toml"), tmp_path) == Path("other.toml")


def test_command_line_wins_over_the_file() -> None:
    config = Config(run={"url": "http://x/mcp", "fail_on": "low", "headers": {"A": "1"}})
    settings = resolve({"command": ["python", "s.py"], "headers": {"B": "2"}}, config)
    assert "url" not in settings and settings["command"] == ["python", "s.py"]
    assert settings["fail_on"] == "low" and settings["timeout"] == 10.0
    assert settings["headers"] == {"A": "1", "B": "2"}


def test_ignores_mark_findings_accepted_everywhere() -> None:
    report = sample_report()
    apply_ignores(
        report,
        [
            Ignore("MCP-SEC-005", "a fake key in the test fixture"),
            Ignore("MCP-SEC-001", "never matches", "no such text"),
            Ignore("MCP-CONF-099", "stale entry"),
        ],
    )
    leak = report.outcomes[2].findings[0]
    assert leak.accepted == "config: a fake key in the test fixture"
    assert report.worst_severity() is Severity.CRITICAL  # SEC-001 is still open
    assert report.unused_ignores == ["MCP-SEC-001 (no such text)", "MCP-CONF-099"]
    results = to_sarif(report)["runs"][0]["results"]
    assert results[1]["suppressions"][0]["kind"] == "external"
    suite = next(
        s
        for s in ET.fromstring(render_junit(report)).iter("testsuite")  # noqa: S314
        if s.attrib["name"] == "security"
    )
    assert suite.attrib["failures"] == "1"  # the accepted one counts as a pass


def test_cli_runs_from_the_config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = json.dumps(ECHO)
    write(tmp_path, f'[run]\ncommand = {command}\nreports = {{ json = "r.json" }}\n')
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["run"])
    assert result.exit_code in (0, 1), result.output
    assert json.loads((tmp_path / "r.json").read_text())["target"].endswith("echo_server.py")
    assert runner.invoke(app, ["run", "--no-config"]).exit_code == 2


def test_cli_reports_a_bad_config_with_exit_2(tmp_path: Path) -> None:
    path = write(tmp_path, "[run]\nmode = 'yolo'")
    result = runner.invoke(app, ["run", "--config", str(path), "--", *ECHO])
    assert result.exit_code == 2 and "mode must be" in result.output
