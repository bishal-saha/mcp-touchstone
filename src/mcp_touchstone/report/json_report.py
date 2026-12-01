"""The JSON report: the canonical, machine-readable form of a run (``schemaVersion`` 1).

Everything a person sees in the terminal is here, plus each finding's fingerprint. Text that came
from the server is untrusted but harmless in JSON; lone surrogates (which some parsers reject) are
replaced so the file is always valid UTF-8.
"""

from __future__ import annotations

import json
import re
from typing import Any

from mcp_touchstone.checks import Status
from mcp_touchstone.report import Report
from mcp_touchstone.report.fingerprint import fingerprint

SCHEMA_VERSION = 1
_SURROGATE = re.compile("[\ud800-\udfff]")


def clean(value: Any) -> Any:
    """``value`` with every string made valid UTF-8 (lone surrogates become U+FFFD)."""
    if isinstance(value, str):
        return _SURROGATE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def summary(report: Report) -> dict[str, Any]:
    counts = {status.value: 0 for status in Status}
    for outcome in report.outcomes:
        counts[outcome.status.value] += 1
    worst = report.worst_severity()
    return {**counts, "worst": worst.label if worst is not None else None}


def to_dict(report: Report) -> dict[str, Any]:
    n = report.negotiation
    inventory = report.inventory
    data: dict[str, Any] = clean(
        {
            "schemaVersion": SCHEMA_VERSION,
            "tool": {"name": "mcp-touchstone", "version": report.tool_version},
            "target": report.target,
            "transport": report.transport,
            "protocol": {"era": n.era.value, "version": n.version, "evidence": n.evidence},
            "server": n.server_info,
            "sandbox": report.sandbox,
            "judge": report.judge,
            "inventory": {
                "tools": [t.get("name") for t in inventory.tools],
                "resources": len(inventory.resources),
                "resourceTemplates": len(inventory.resource_templates),
                "prompts": [p.get("name") for p in inventory.prompts],
                "notes": inventory.notes,
            },
            "calls": report.calls,
            "toolCalls": report.tool_calls,
            "summary": summary(report),
            "unusedIgnores": report.unused_ignores,
            "staleBaseline": report.stale,
            "outcomes": [
                {
                    "id": o.check_id,
                    "title": o.title,
                    "suite": o.suite,
                    "status": o.status.value,
                    "reason": o.reason,
                    "findings": [
                        {
                            "severity": f.severity.label,
                            "message": f.message,
                            "evidence": f.evidence,
                            "fingerprint": fingerprint(f),
                            "accepted": f.accepted,
                        }
                        for f in o.findings
                    ],
                }
                for o in report.outcomes
            ],
        }
    )
    return data


def render_json(report: Report) -> str:
    return json.dumps(to_dict(report), indent=2, ensure_ascii=False) + "\n"
