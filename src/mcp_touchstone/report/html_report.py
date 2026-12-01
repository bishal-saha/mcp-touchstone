"""A self-contained HTML report: one file, no JavaScript, no external assets.

Server text is hostile by assumption, so the page has two independent defences:

1. every value goes through ``esc()``: control and direction-changing characters are replaced
   (as in the terminal), then ``html.escape`` turns ``<``, ``>``, ``&`` and quotes into entities;
2. a Content-Security-Policy meta tag (``default-src 'none'``) forbids scripts, frames, images
   and network requests outright, so even an escaping bug could not run code.

Findings use native ``<details>`` elements to fold, which need no script.
"""

from __future__ import annotations

import html
from collections import defaultdict

from mcp_touchstone.checks import Outcome, Status
from mcp_touchstone.report import Report
from mcp_touchstone.report.json_report import summary
from mcp_touchstone.report.terminal import safe_text

CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; form-action 'none'"
MARK = {Status.PASSED: "✔", Status.FAILED: "✘", Status.SKIPPED: "-", Status.ERROR: "!"}

STYLE = """
:root { --bg:#fff; --fg:#1d2330; --muted:#5b6475; --line:#e3e6ec; --card:#f7f8fa;
  --pass:#1a7f37; --fail:#c62828; --skip:#6b7280; --err:#b26a00; --crit:#7f1d1d; }
@media (prefers-color-scheme: dark) { :root { --bg:#14171c; --fg:#e6e8ec; --muted:#9aa3b2;
  --line:#2a2f38; --card:#1b1f26; --pass:#4ac26b; --fail:#ff6b6b; --skip:#8b93a1;
  --err:#e3a33c; --crit:#ff8a8a; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 960px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 1.5rem; margin: 0 0 4px; } h2 { font-size: 1.1rem; margin: 32px 0 8px; }
.meta { color: var(--muted); margin: 0 0 16px; }
dl { display:grid; grid-template-columns: max-content 1fr; gap: 4px 16px; margin: 0; }
dt { color: var(--muted); } dd { margin: 0; overflow-wrap: anywhere; }
.counts { display:flex; flex-wrap:wrap; gap: 8px; margin: 16px 0; }
.count { background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 14px; } .count b { font-size: 1.2rem; display:block; }
.suite { border-top: 1px solid var(--line); padding-top: 8px; }
.check { padding: 6px 0; } .check .id { font-family: ui-monospace, monospace; }
.passed { color: var(--pass); } .failed { color: var(--fail); } .skipped { color: var(--skip); }
.error { color: var(--err); } .reason { color: var(--muted); }
details { margin: 4px 0 4px 24px; } summary { cursor: pointer; }
.sev { font-weight: 600; text-transform: uppercase; font-size: .75rem; }
.sev-critical { color: var(--crit); } .sev-high { color: var(--fail); }
.sev-medium { color: var(--err); } .sev-low, .sev-info { color: var(--muted); }
pre { background: var(--card); border: 1px solid var(--line); border-radius: 6px;
  padding: 8px 10px; white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0; }
footer { margin-top: 40px; color: var(--muted); font-size: .85rem; }
"""


def esc(value: object) -> str:
    """Safe to place in HTML text or a quoted attribute."""
    return html.escape(safe_text(value), quote=True)


def _outcome(outcome: Outcome) -> str:
    status = outcome.status.value
    parts = [
        f'<div class="check"><span class="{status}">{MARK[outcome.status]}</span> '
        f'<span class="id">{esc(outcome.check_id)}</span> {esc(outcome.title)}'
    ]
    if outcome.reason:
        parts.append(f' <span class="reason">({esc(outcome.reason)})</span>')
    for finding in outcome.findings:
        label = finding.severity.label
        accepted = (
            f' <span class="reason">(accepted, {esc(finding.accepted)})</span>'
            if finding.accepted
            else ""
        )
        parts.append(
            f"<details{'' if finding.accepted else ' open'}><summary>"
            f'<span class="sev sev-{label}">{label}</span> '
            f"{esc(finding.message)}{accepted}</summary>"
        )
        if finding.evidence:
            parts.append(f"<pre>{esc(finding.evidence)}</pre>")
        parts.append("</details>")
    parts.append("</div>")
    return "".join(parts)


def render_html(report: Report) -> str:
    n = report.negotiation
    counts = summary(report)
    server = n.server_info or {}
    rows = [
        ("Target", f"{report.target} ({report.transport})"),
        ("Server", f"{server.get('name', '?')} {server.get('version', '')}".strip()),
        ("Protocol", f"{n.version} ({n.era.value})"),
    ]
    if report.sandbox:
        rows.append(("Sandbox", report.sandbox))
    if report.judge:
        rows.append(("Judge", report.judge))
    calls = ", ".join(f"{m} x{c}" for m, c in sorted(report.calls.items())) or "none"
    tools = (
        ", ".join(f"{t} with {c} input(s)" for t, c in sorted(report.tool_calls.items())) or "none"
    )
    rows += [("Calls made", calls), ("Tools called", tools)]

    by_suite: dict[str, list[Outcome]] = defaultdict(list)
    for outcome in report.outcomes:
        by_suite[outcome.suite].append(outcome)
    suites = "".join(
        f'<section class="suite"><h3>{esc(suite)}</h3>'
        + "".join(_outcome(o) for o in by_suite[suite])
        + "</section>"
        for suite in sorted(by_suite)
    )
    count_boxes = "".join(
        f'<div class="count {key}"><b>{counts[key]}</b>{label}</div>'
        for key, label in [
            ("passed", "passed"),
            ("failed", "failed"),
            ("skipped", "skipped"),
            ("error", "errors"),
        ]
    )
    worst = counts["worst"]
    verdict = f"worst finding: {worst}" if worst else "no findings"
    stale = "".join(
        f'<p class="failed">Stale baseline entry (fixed? remove it): {esc(s)}</p>'
        for s in report.stale
    )
    details = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in rows)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<title>MCP Touchstone report</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>MCP Touchstone report</h1>
<p class="meta">mcp-touchstone {esc(report.tool_version)} · {esc(verdict)}</p>
<dl>{details}</dl>
<div class="counts">{count_boxes}</div>
{stale}<h2>Checks</h2>
{suites}
<footer>Text from the server is shown escaped; this page runs no scripts.</footer>
</main>
</body>
</html>
"""
