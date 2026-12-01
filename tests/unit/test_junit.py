"""p6-s03: JUnit XML."""

import xml.etree.ElementTree as ET

from mcp_touchstone.report.junit import render_junit, xml_text
from tests.reports import HOSTILE, sample_report


def test_structure_and_counts() -> None:
    root = ET.fromstring(render_junit(sample_report()))  # noqa: S314 - our own output
    assert root.attrib == {
        "name": "mcp-touchstone",
        "tests": "5",
        "failures": "2",
        "errors": "1",
        "skipped": "1",
    }
    suites = {s.attrib["name"]: s for s in root.iter("testsuite")}
    assert set(suites) == {"conformance", "robustness", "security"}
    security = suites["security"]
    assert security.attrib["failures"] == "2" and security.attrib["skipped"] == "1"
    failure = security.find("testcase/failure")
    assert failure is not None and failure.attrib["type"] == "critical"
    assert suites["robustness"].find("testcase/error").attrib["message"] == "KeyError: x"


def test_xml_text_replaces_what_xml_cannot_hold() -> None:
    cleaned = xml_text(HOSTILE)
    assert "\x1b" not in cleaned and "\ud800" not in cleaned
    assert "<script>" in cleaned  # escaping is ElementTree's job, and it does it
    assert "<script>" not in render_junit(sample_report())
