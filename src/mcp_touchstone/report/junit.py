"""JUnit XML: the format every CI system shows as a test summary (GitLab, Jenkins, Azure, …).

Each suite is a ``<testsuite>``, each check a ``<testcase>``: a failed check carries a
``<failure>`` with its findings, a skipped one ``<skipped>`` with the reason, a crashed one
``<error>``. Server text may hold characters XML 1.0 cannot represent (control codes, lone
surrogates); they are replaced, and ElementTree escapes the rest.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict

from mcp_touchstone.checks import Outcome, Status
from mcp_touchstone.report import Report

# Not allowed in XML 1.0 at all, even escaped.
_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def xml_text(value: object) -> str:
    return _INVALID_XML.sub("�", str(value))


def _counts(outcomes: list[Outcome]) -> dict[str, str]:
    def count(status: Status) -> str:
        return str(sum(1 for o in outcomes if o.status is status and not _all_accepted(o)))

    return {
        "tests": str(len(outcomes)),
        "failures": count(Status.FAILED),
        "errors": count(Status.ERROR),
        "skipped": count(Status.SKIPPED),
    }


def _all_accepted(outcome: Outcome) -> bool:
    return bool(outcome.findings) and all(f.accepted for f in outcome.findings)


def _testcase(parent: ET.Element, outcome: Outcome) -> None:
    case = ET.SubElement(
        parent,
        "testcase",
        {
            "classname": f"mcp-touchstone.{outcome.suite}",
            "name": xml_text(f"{outcome.check_id} {outcome.title}"),
        },
    )
    open_findings = [f for f in outcome.findings if f.accepted is None]
    if outcome.status is Status.FAILED and not open_findings:
        # Every finding is accepted: a pass for CI, with the reasons kept in the output.
        out = ET.SubElement(case, "system-out")
        out.text = xml_text(
            "\n".join(
                f"accepted [{f.severity.label}] {f.message} ({f.accepted})"
                for f in outcome.findings
            )
        )
    elif outcome.status is Status.FAILED:
        worst = max(open_findings, key=lambda f: f.severity, default=None)
        lines = [
            f"[{f.severity.label}] {f.message}"
            + (f" (accepted, {f.accepted})" if f.accepted else "")
            + (f"\n    {f.evidence}" if f.evidence else "")
            for f in outcome.findings
        ]
        failure = ET.SubElement(
            case,
            "failure",
            {
                "type": worst.severity.label if worst else "failed",
                "message": xml_text(worst.message if worst else outcome.title),
            },
        )
        failure.text = xml_text("\n".join(lines))
    elif outcome.status is Status.SKIPPED:
        ET.SubElement(case, "skipped", {"message": xml_text(outcome.reason)})
    elif outcome.status is Status.ERROR:
        ET.SubElement(case, "error", {"message": xml_text(outcome.reason)})


def render_junit(report: Report) -> str:
    root = ET.Element("testsuites", {"name": "mcp-touchstone", **_counts(report.outcomes)})
    by_suite: dict[str, list[Outcome]] = defaultdict(list)
    for outcome in report.outcomes:
        by_suite[outcome.suite].append(outcome)
    for suite in sorted(by_suite):
        element = ET.SubElement(root, "testsuite", {"name": suite, **_counts(by_suite[suite])})
        properties = ET.SubElement(element, "properties")
        for name, value in [
            ("target", report.target),
            ("transport", report.transport),
            ("protocol", report.negotiation.version),
            ("mcp-touchstone", report.tool_version),
        ]:
            ET.SubElement(properties, "property", {"name": name, "value": xml_text(value)})
        for outcome in by_suite[suite]:
            _testcase(element, outcome)
    if report.stale:
        counts = {"tests": "1", "failures": "1", "errors": "0", "skipped": "0"}
        element = ET.SubElement(root, "testsuite", {"name": "baseline", **counts})
        case = ET.SubElement(
            element,
            "testcase",
            {"classname": "mcp-touchstone.baseline", "name": "no stale entries"},
        )
        failure = ET.SubElement(
            case,
            "failure",
            {"type": "stale", "message": "fixed findings are still in the baseline"},
        )
        failure.text = xml_text("\n".join(report.stale))
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
