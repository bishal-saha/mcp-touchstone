"""Print a report for people.

Everything that came from the server (names, descriptions, versions, capability names, evidence)
is untrusted: it goes through ``safe_text`` and is printed as plain ``Text``, so neither Rich markup
like ``[red]``, nor terminal escape codes, nor Unicode tricks (bidi overrides that reverse text,
line separators, lone surrogates) can change what the reader sees.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from rich.console import Console
from rich.text import Text

from mcp_touchstone.checks import Outcome, Severity, Status
from mcp_touchstone.report import Report

# C0/C1 controls (except tab, newline), bidi marks and overrides, line/paragraph separators.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]")
_MARK = {Status.PASSED: "✔", Status.FAILED: "✘", Status.SKIPPED: "-", Status.ERROR: "!"}
_STYLE = {
    Status.PASSED: "green",
    Status.FAILED: "red",
    Status.SKIPPED: "dim",
    Status.ERROR: "yellow",
}


def safe_text(value: object) -> str:
    """Make server text safe to print: no control codes, no bidi tricks, no lone surrogates."""
    text = str(value).encode("utf-8", "replace").decode("utf-8")  # lone surrogate -> "?"
    return _CONTROL.sub("\ufffd", text)


def _first_line(value: object) -> str:
    text = safe_text(value).strip()
    return text.splitlines()[0] if text else ""


def _line(label: str, value: str, style: str = "") -> Text:
    text = Text(f"{label:<10} ", style="bold")
    text.append(value, style=style)
    return text


def render_terminal(report: Report, console: Console) -> None:
    n = report.negotiation
    console.print(Text(f"MCP Touchstone {report.tool_version}", style="bold"))
    console.print(_line("Target", f"{safe_text(report.target)}  ({report.transport})"))
    if n.server_info:
        name = safe_text(n.server_info.get("name", "?"))
        version = safe_text(n.server_info.get("version", ""))
        console.print(_line("Server", f"{name} {version}".strip()))
    console.print(_line("Protocol", f"{safe_text(n.version)} ({n.era.value})"))
    if report.sandbox:
        console.print(_line("Sandbox", report.sandbox))
    if report.judge:
        console.print(_line("Judge", report.judge))
    offers = ", ".join(safe_text(name) for name in sorted(n.capabilities))
    console.print(_line("Offers", offers or "nothing declared"))

    console.print(Text("\nHow the version was chosen", style="bold"))
    for line in n.evidence:
        console.print(Text(f"  \u2022 {safe_text(line)}"))

    _render_items(console, "Tools", report.inventory.tools, "name")
    _render_items(console, "Resources", report.inventory.resources, "uri")
    _render_items(console, "Resource templates", report.inventory.resource_templates, "uriTemplate")
    _render_items(console, "Prompts", report.inventory.prompts, "name")
    if report.inventory.notes:
        console.print(Text("\nListing problems", style="bold yellow"))
        for note in report.inventory.notes:
            console.print(Text(f"  \u2022 {safe_text(note)}"))

    _render_outcomes(console, report.outcomes)
    _render_calls(console, report.calls, report.tool_calls, official_ran=report.official_ran)
    _render_notes(console, report)
    _render_summary(console, report)


def _render_items(console: Console, title: str, items: list[dict[str, Any]], key: str) -> None:
    if not items:
        return
    console.print(Text(f"\n{title} ({len(items)})", style="bold"))
    width = min(max(len(safe_text(item.get(key, "?"))) for item in items), 40)
    for item in items:
        name = safe_text(item.get(key, "?"))
        line = Text(f"  {name:<{width}}  ", style="cyan")
        line.append(_first_line(item.get("description", "")))
        console.print(line)


def _render_outcomes(console: Console, outcomes: list[Outcome]) -> None:
    console.print(Text("\nChecks", style="bold"))
    by_suite: dict[str, list[Outcome]] = defaultdict(list)
    for outcome in outcomes:
        by_suite[outcome.suite].append(outcome)
    for suite in sorted(by_suite):
        console.print(Text(f"  {suite}", style="bold"))
        shown = by_suite[suite]
        if suite == "official":  # can be 150+ checks: count the passes, list the rest
            passed = sum(1 for o in shown if o.status is Status.PASSED)
            console.print(Text(f"    {passed} official checks passed", style="green"))
            shown = [o for o in shown if o.status is not Status.PASSED]
        for outcome in shown:
            line = Text(f"    {_MARK[outcome.status]} ", style=_STYLE[outcome.status])
            line.append(f"{outcome.check_id}  {outcome.title}")
            if outcome.reason:
                line.append(f"  ({safe_text(outcome.reason)})", style="dim")
            console.print(line)
            for finding in outcome.findings:
                style = "dim" if finding.accepted else "red"
                detail = Text(f"        [{finding.severity.label}] ", style=style)
                detail.append(safe_text(finding.message))
                if finding.accepted:
                    detail.append(f"  (accepted, {safe_text(finding.accepted)})", style="dim")
                console.print(detail)
                for evidence in safe_text(finding.evidence).splitlines():
                    console.print(Text(f"          │ {evidence}", style="dim"))


def _render_calls(
    console: Console,
    calls: dict[str, int],
    tool_calls: dict[str, int],
    *,
    official_ran: bool = False,
) -> None:
    made = ", ".join(f"{method} x{count}" for method, count in sorted(calls.items()))
    line = Text("\nCalls made by mcp-touchstone: ", style="bold")
    line.append(made or "none")
    console.print(line)
    tools = Text("Tools called: ", style="bold")
    if tool_calls:
        tools.append(
            ", ".join(
                f"{safe_text(name)} with {count} input{'s' if count != 1 else ''}"
                for name, count in sorted(tool_calls.items())
            )
        )
    else:
        tools.append("none", style="dim")
    console.print(tools)
    if official_ran:
        console.print(
            Text(
                "The official suite also ran and called the server's tools. Some of its scenarios "
                'expect the SDKs\' test fixture (the "everything server"); a real server can fail '
                "those without a defect. Official failures are medium at most, info when the suite "
                "does not score them.",
                style="yellow",
            )
        )


def _render_notes(console: Console, report: Report) -> None:
    accepted = sum(1 for finding in report.findings() if finding.accepted)
    if accepted:
        console.print(Text(f"Accepted findings (not counted): {accepted}", style="dim"))
    for entry in report.stale:
        console.print(
            Text(
                f"Stale baseline entry (fixed? remove it from the baseline): {safe_text(entry)}",
                style="bold red",
            )
        )
    for entry in report.unused_ignores:
        console.print(
            Text(
                f"Config [[ignore]] {safe_text(entry)} matched nothing: if the problem is fixed, "
                "remove the entry.",
                style="yellow",
            )
        )


def _render_summary(console: Console, report: Report) -> None:
    counts = {status: 0 for status in Status}
    for outcome in report.outcomes:
        counts[outcome.status] += 1
    worst = report.worst_severity()
    summary = (
        f"{counts[Status.PASSED]} passed, {counts[Status.FAILED]} failed, "
        f"{counts[Status.SKIPPED]} skipped, {counts[Status.ERROR]} errors"
    )
    if worst is not None:
        summary += f" (worst: {worst.label})"
    if worst is not None and worst >= Severity.HIGH:
        style = "red"
    elif counts[Status.ERROR] or worst is not None:
        style = "yellow"
    else:
        style = "green"
    console.print(Text(f"Result: {summary}", style=f"bold {style}"))
