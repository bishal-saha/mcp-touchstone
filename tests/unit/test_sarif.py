"""p6-s02: SARIF 2.1.0 for GitHub code scanning."""

import json
from pathlib import Path

from jsonschema import Draft4Validator

from mcp_touchstone.checks import Outcome, Status
from mcp_touchstone.report.sarif import default_source, render_sarif, to_sarif
from tests.reports import sample_report

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "sarif" / "sarif-schema-2.1.0.json").read_text()
)


def test_valid_against_the_official_schema() -> None:
    report = sample_report()
    report.source = "server.py"
    errors = sorted(Draft4Validator(SCHEMA).iter_errors(json.loads(render_sarif(report))), key=str)
    assert errors == []


def test_every_result_has_a_location_and_its_own_fingerprint() -> None:
    report = sample_report()
    report.source = "server.py"
    run = to_sarif(report)["runs"][0]
    results = run["results"]
    assert len(results) == 2  # only failed outcomes become results
    for result in results:
        location = result["locations"][0]["physicalLocation"]
        assert location["artifactLocation"]["uri"] == "server.py"
        assert location["region"]["startLine"] == 1
    hashes = {r["partialFingerprints"]["primaryLocationLineHash"] for r in results}
    assert len(hashes) == 2
    assert [r["level"] for r in results] == ["error", "error"]


def test_security_rules_carry_severity_and_owasp_tags() -> None:
    rules = {r["id"]: r for r in to_sarif(sample_report())["runs"][0]["tool"]["driver"]["rules"]}
    poisoning = rules["MCP-SEC-001"]["properties"]
    assert poisoning["security-severity"] == "8.0"  # the check's default: high
    assert {"security", "owasp-mcp:MCP03", "owasp-mcp:MCP06"} <= set(poisoning["tags"])
    assert poisoning["precision"] == "medium"
    assert rules["MCP-SEC-005"]["helpUri"].endswith("docs/checks/MCP-SEC-005.md")


def test_errors_become_notifications_and_official_scenarios_get_a_rule() -> None:
    report = sample_report()
    report.outcomes.append(
        Outcome("official:tools-call", "tools/call works", "official", Status.FAILED)
    )
    run = to_sarif(report)["runs"][0]
    invocation = run["invocations"][0]
    assert invocation["executionSuccessful"] is False
    assert (
        "MCP-ROB-002 could not run"
        in invocation["toolExecutionNotifications"][0]["message"]["text"]
    )
    assert "official:tools-call" in [r["id"] for r in run["tool"]["driver"]["rules"]]


def test_default_source(tmp_path: Path) -> None:
    (tmp_path / "srv").mkdir()
    (tmp_path / "srv" / "main.py").write_text("")
    assert default_source(["python", "srv/main.py"], tmp_path) == "srv/main.py"
    assert default_source(["npx", "-y", "pkg"], tmp_path) is None
    (tmp_path / "README.md").write_text("")
    assert default_source(["npx", "pkg"], tmp_path) == "README.md"
    assert default_source(["python", "/etc/passwd"], tmp_path) == "README.md"  # outside the folder
