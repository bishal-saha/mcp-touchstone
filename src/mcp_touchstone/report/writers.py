"""Every machine-readable report format, by name (``--report FORMAT=PATH``, ``--format``)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from mcp_touchstone.report import Report
from mcp_touchstone.report.html_report import render_html
from mcp_touchstone.report.json_report import render_json
from mcp_touchstone.report.junit import render_junit
from mcp_touchstone.report.sarif import render_sarif

Writer = Callable[[Report], str]

WRITERS: dict[str, Writer] = {
    "html": render_html,
    "json": render_json,
    "junit": render_junit,
    "sarif": render_sarif,
}


def parse_report_option(value: str) -> tuple[str, Path]:
    """``"sarif=out/results.sarif"`` → ``("sarif", Path(...))``; bad input raises ValueError."""
    kind, sep, path = value.partition("=")
    kind = kind.strip().lower()
    if not sep or not path.strip():
        raise ValueError(f"--report must look like FORMAT=PATH, got {value!r}")
    if kind not in WRITERS:
        raise ValueError(
            f"unknown report format {kind!r}; choose from {', '.join(sorted(WRITERS))}"
        )
    return kind, Path(path.strip())


def write_reports(report: Report, targets: list[tuple[str, Path]]) -> list[Path]:
    written = []
    for kind, path in targets:
        if path.parent != Path():
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(WRITERS[kind](report), encoding="utf-8")
        written.append(path)
    return written
