"""SARIF 2.1.0, the format GitHub code scanning (and most CI security dashboards) reads.

GitHub's rules shape this file (docs: "SARIF support for code scanning", checked 2026-12-01):

* a result is only shown with a location, so every result points at ``report.source`` (the
  server's entry file, or ``--sarif-location``), line 1: an MCP server's problems are about its
  behaviour, not a line of code;
* GitHub matches alerts between runs by rule, location and ``primaryLocationLineHash``. Left out,
  upload-sarif would hash line 1 for every result and merge different findings into one alert, so
  it is set to the finding's own fingerprint;
* no ``automationDetails``: upload-sarif sets it from its ``category`` input only when the file has
  none, and a fixed id would make two servers in one repository overwrite each other's alerts;
* security rules carry ``security-severity`` (critical ≥ 9.0, high 7.0 to 8.9, medium 4.0 to 6.9,
  low 0.1 to 3.9) and the ``security`` tag; OWASP MCP Top 10 ids (2025, beta) become tags.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

from mcp_touchstone.checks import REGISTRY, Check, Finding, Outcome, Severity, Status, all_checks
from mcp_touchstone.report import Report
from mcp_touchstone.report.fingerprint import fingerprint
from mcp_touchstone.report.json_report import clean

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
INFORMATION_URI = "https://github.com/bishal-saha/mcp-touchstone"
DOCS_URI = INFORMATION_URI + "/blob/main/docs/checks/{id}.md"
OWASP_URI = "https://owasp.org/www-project-mcp-top-10/"
LEVEL = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}
SECURITY_SEVERITY = {
    Severity.CRITICAL: "9.5",
    Severity.HIGH: "8.0",
    Severity.MEDIUM: "5.5",
    Severity.LOW: "2.0",
}
DEFAULT_SOURCE = "README.md"


def default_source(command: list[str] | None, root: Path | None = None) -> str | None:
    """Where SARIF results point: the first argument of the server command that is a file in
    this folder (``python server.py`` → ``server.py``), else the config file or the README."""
    root = root or Path.cwd()
    for arg in command or []:
        candidate = (root / arg).resolve()
        if candidate.is_file() and candidate.is_relative_to(root.resolve()):
            return candidate.relative_to(root.resolve()).as_posix()
    for name in ("mcp-touchstone.toml", DEFAULT_SOURCE):
        if (root / name).is_file():
            return name
    return None


def _rule(check_id: str, outcome: Outcome) -> dict[str, Any]:
    check: type[Check] | None = REGISTRY.get(check_id)
    if check is None:  # an official-suite scenario: only its outcome is known
        return {
            "id": check_id,
            "name": check_id,
            "shortDescription": {"text": outcome.title or check_id},
            "fullDescription": {"text": outcome.title or check_id},
            "help": {"text": "A scenario of the official MCP conformance suite."},
            "defaultConfiguration": {"level": "warning"},
            "properties": {"tags": [outcome.suite, "mcp"], "precision": "medium"},
        }
    doc = inspect.cleandoc(check.__doc__ or check.title)
    summary, _, body = doc.partition("\n\n")
    tags = [check.suite, "mcp"]
    properties: dict[str, Any] = {"precision": check.precision}
    if check.suite == "security":
        tags.append("security")
        if check.severity in SECURITY_SEVERITY:
            properties["security-severity"] = SECURITY_SEVERITY[check.severity]
    tags += [f"owasp-mcp:{item}" for item in check.owasp]
    properties["tags"] = list(dict.fromkeys(tags))  # SARIF: tags must be unique
    docs = DOCS_URI.format(id=check.id)
    help_text = f"{summary}\n\n{body}".strip()
    owasp = f"\n\nOWASP MCP Top 10 (2025, beta): {', '.join(check.owasp)}." if check.owasp else ""
    return {
        "id": check.id,
        "name": check.__name__,
        "shortDescription": {"text": check.title},
        "fullDescription": {"text": summary.strip() or check.title},
        "help": {
            "text": help_text + owasp,
            "markdown": f"{help_text}{owasp}\n\n[{check.id} documentation]({docs})",
        },
        "helpUri": docs,
        "defaultConfiguration": {"level": LEVEL[check.severity]},
        "properties": properties,
    }


def _result(finding: Finding, rule_index: int, source: str) -> dict[str, Any]:
    text = finding.message + (f"\n{finding.evidence}" if finding.evidence else "")
    result: dict[str, Any] = {
        "ruleId": finding.check_id,
        "ruleIndex": rule_index,
        "level": LEVEL[finding.severity],
        "message": {"text": text},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": source, "uriBaseId": "%SRCROOT%"},
                    "region": {"startLine": 1},
                }
            }
        ],
        "partialFingerprints": {"primaryLocationLineHash": fingerprint(finding)},
        "properties": {"severity": finding.severity.label},
    }
    if finding.accepted:
        # Shown on GitHub as dismissed, with the reason, instead of disappearing.
        result["suppressions"] = [{"kind": "external", "justification": finding.accepted}]
    return result


def to_sarif(report: Report) -> dict[str, Any]:
    all_checks()  # make sure the registry is loaded
    source = report.source or DEFAULT_SOURCE
    rules: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    notifications: list[dict[str, Any]] = []
    for outcome in report.outcomes:
        if outcome.status is Status.ERROR:
            notifications.append(
                {
                    "level": "error",
                    "message": {"text": f"{outcome.check_id} could not run: {outcome.reason}"},
                    "associatedRule": {"id": outcome.check_id},
                }
            )
        if outcome.status is not Status.FAILED:
            continue
        if outcome.check_id not in index:
            index[outcome.check_id] = len(rules)
            rules.append(_rule(outcome.check_id, outcome))
        for finding in outcome.findings:
            results.append(_result(finding, index[outcome.check_id], source))
    run: dict[str, Any] = {
        "tool": {
            "driver": {
                "name": "mcp-touchstone",
                "version": report.tool_version,
                "semanticVersion": report.tool_version,
                "informationUri": INFORMATION_URI,
                "rules": rules,
            }
        },
        "invocations": [
            {
                "executionSuccessful": not notifications,
                "toolExecutionNotifications": notifications,
                "properties": {
                    "target": report.target,
                    "transport": report.transport,
                    "protocol": report.negotiation.version,
                },
            }
        ],
        "results": results,
        "properties": {"owaspMcpTop10": OWASP_URI},
    }
    data: dict[str, Any] = clean({"$schema": SARIF_SCHEMA, "version": "2.1.0", "runs": [run]})
    return data


def render_sarif(report: Report) -> str:
    return json.dumps(to_sarif(report), indent=2, ensure_ascii=False) + "\n"
