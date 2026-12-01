"""Adopting mcp-touchstone on a server that already has findings: the baseline file.

``--write-baseline FILE`` records today's open findings. Later runs with ``--baseline FILE``:

* a finding in the baseline is **known**: reported, marked accepted, does not fail the run;
* a finding not in it is **new** and counts as usual;
* a baseline entry whose check ran but no longer finds it is **stale**: the problem is fixed, so
  the entry must go. Stale entries fail the run, so the baseline can only shrink.

Findings are matched by fingerprint (check id + message with numbers normalised), never by
position, so reordering or a changed port does not churn the file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from mcp_touchstone.checks import Status
from mcp_touchstone.report import Report
from mcp_touchstone.report.fingerprint import fingerprint
from mcp_touchstone.report.json_report import clean

BASELINE_VERSION = 1


@dataclass(frozen=True)
class Entry:
    check: str
    fingerprint: str
    message: str


def write_baseline(report: Report, path: Path) -> int:
    """Record every open finding (config-accepted ones are already accounted for)."""
    entries = sorted(
        {(f.check_id, fingerprint(f), f.message) for f in report.findings() if f.accepted is None}
    )
    data = {
        "version": BASELINE_VERSION,
        "target": report.target,
        "findings": [
            {"check": check, "fingerprint": fp, "message": message}
            for check, fp, message in entries
        ],
    }
    path.write_text(json.dumps(clean(data), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return len(entries)


def read_baseline(path: Path) -> list[Entry]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != BASELINE_VERSION:
            raise ValueError(f"unknown baseline version {data.get('version')!r}")
        return [
            Entry(str(item["check"]), str(item["fingerprint"]), str(item.get("message", "")))
            for item in data["findings"]
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{path} is not a mcp-touchstone baseline: {exc}") from exc


def apply_baseline(report: Report, entries: list[Entry]) -> None:
    """Mark known findings accepted; record stale entries in ``report.stale``."""
    known = {entry.fingerprint for entry in entries}
    seen: set[str] = set()
    for outcome in report.outcomes:
        marked = []
        for finding in outcome.findings:
            fp = fingerprint(finding)
            if fp in known:
                seen.add(fp)
                if finding.accepted is None:
                    finding = replace(finding, accepted="baseline: known finding")
            marked.append(finding)
        outcome.findings = marked
    ran = {o.check_id for o in report.outcomes if o.status in (Status.PASSED, Status.FAILED)}
    report.stale = [
        f"{entry.check}: {entry.message}"
        for entry in entries
        if entry.fingerprint not in seen and entry.check in ran
    ]
