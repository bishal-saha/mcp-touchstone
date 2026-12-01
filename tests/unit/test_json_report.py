"""p6-s01: the JSON report, fingerprints and --report."""

import json
from pathlib import Path

import pytest

from mcp_touchstone.checks import Finding, Severity
from mcp_touchstone.report.fingerprint import fingerprint, normalise
from mcp_touchstone.report.json_report import SCHEMA_VERSION, render_json
from mcp_touchstone.report.writers import parse_report_option, write_reports
from tests.reports import sample_report


def test_json_report_shape() -> None:
    data = json.loads(render_json(sample_report()))
    assert data["schemaVersion"] == SCHEMA_VERSION
    assert data["summary"] == {
        "passed": 1,
        "failed": 2,
        "skipped": 1,
        "error": 1,
        "worst": "critical",
    }
    finding = data["outcomes"][1]["findings"][0]
    assert finding["severity"] == "critical" and len(finding["fingerprint"]) == 32
    assert data["toolCalls"] == {"get_weather": 3}


def test_json_is_valid_utf8_even_with_lone_surrogates() -> None:
    text = render_json(sample_report())
    text.encode("utf-8")  # would raise on a lone surrogate
    assert "�" in text


def test_fingerprints_ignore_numbers_and_spacing() -> None:
    a = Finding("MCP-X-001", Severity.LOW, "port 8123  timed out after 10 s")
    b = Finding("MCP-X-001", Severity.HIGH, "port 9999 timed out after 3 s")
    c = Finding("MCP-X-002", Severity.LOW, "port 8123 timed out after 10 s")
    assert fingerprint(a) == fingerprint(b) != fingerprint(c)
    assert normalise("a  1\n2") == "a # #"


def test_parse_report_option() -> None:
    assert parse_report_option("JSON=out/r.json") == ("json", Path("out/r.json"))
    for bad in ["json", "json=", "pdf=x.pdf"]:
        with pytest.raises(ValueError):
            parse_report_option(bad)


def test_write_reports_creates_folders(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "r.json"
    write_reports(sample_report(), [("json", target)])
    assert json.loads(target.read_text())["target"].endswith("x.py")
