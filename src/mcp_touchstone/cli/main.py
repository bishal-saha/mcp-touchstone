"""The ``mcp-touchstone`` command (alias ``touchstone``).

Exit codes: 0 = no finding at or above ``--fail-on``; 1 = at least one, or a check crashed; 2 = the
run could not get as far as the checks (bad arguments, server would not start, no MCP era agreed).
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import anyio
import typer
from rich.console import Console
from rich.text import Text

from mcp_touchstone import __version__
from mcp_touchstone.checks import Severity, all_checks, select_checks
from mcp_touchstone.docs import write_docs
from mcp_touchstone.judge import DEFAULT_BUDGET_USD, DEFAULT_MODEL, make_judge
from mcp_touchstone.official import OFFICIAL_PACKAGE
from mcp_touchstone.report import OfficialOptions, RunFailed, Target, run_target
from mcp_touchstone.report.json_report import render_json
from mcp_touchstone.report.sarif import default_source
from mcp_touchstone.report.terminal import render_terminal, safe_text
from mcp_touchstone.report.writers import WRITERS, parse_report_option, write_reports
from mcp_touchstone.sandbox import SandboxSpec
from mcp_touchstone.session import ToolPolicy

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Conformance, robustness and security tests for MCP servers.",
)


class ProfileChoice(StrEnum):
    auto = "auto"
    modern = "modern"
    legacy = "legacy"


class ModeChoice(StrEnum):
    safe = "safe"
    sandbox = "sandbox"


class JudgeChoice(StrEnum):
    off = "off"
    mock = "mock"
    claude = "claude"


class FormatChoice(StrEnum):
    terminal = "terminal"
    json = "json"


class SeverityChoice(StrEnum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


def parse_headers(values: list[str]) -> dict[str, str]:
    """``["Authorization: Bearer x"]`` → ``{"Authorization": "Bearer x"}``; bad input raises."""
    headers: dict[str, str] = {}
    for value in values:
        name, sep, content = value.partition(":")
        name, content = name.strip(), content.strip()
        if not sep or not name or any(c.isspace() for c in name) or not content:
            raise ValueError(f'--header must look like "Name: value", got {value!r}')
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in name + content):
            raise ValueError(f"--header {name!r} contains a control character")
        headers[name] = content
    return headers


def _version(value: bool) -> None:
    if value:
        typer.echo(f"mcp-touchstone {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Conformance, robustness and security tests for MCP servers."""


@app.command()
def run(
    command: Annotated[
        list[str] | None,
        typer.Argument(help="Command that starts a stdio server; put it after --"),
    ] = None,
    url: Annotated[str | None, typer.Option(help="URL of a Streamable HTTP server.")] = None,
    profile: Annotated[
        ProfileChoice, typer.Option(help="Spec era: detect it, or force modern or legacy.")
    ] = ProfileChoice.auto,
    timeout: Annotated[float, typer.Option(min=0.1, help="Seconds to wait for each reply.")] = 10.0,
    fail_on: Annotated[
        SeverityChoice, typer.Option(help="Exit 1 if any finding is at least this severe.")
    ] = SeverityChoice.high,
    with_official: Annotated[
        bool, typer.Option(help="Also run the official MCP conformance suite (HTTP only).")
    ] = False,
    i_own_this_server: Annotated[
        bool,
        typer.Option(
            help="Allow tests that call tools (the official suite does). Only on a "
            "server you own, ideally a test instance."
        ),
    ] = False,
    official_package: Annotated[
        str, typer.Option(help="npm package (and version) of the official suite.")
    ] = OFFICIAL_PACKAGE,
    mode: Annotated[
        ModeChoice,
        typer.Option(
            help="safe: call only read-only tools. sandbox: run a stdio server in Docker "
            "(no network, read-only) and allow every tool."
        ),
    ] = ModeChoice.safe,
    sandbox_image: Annotated[
        str | None,
        typer.Option(help="Docker image for --mode sandbox (default: from the command)."),
    ] = None,
    sandbox_mount: Annotated[
        str, typer.Option(help="Folder mounted read-only at /work in the sandbox, or 'none'.")
    ] = ".",
    fuzz_budget: Annotated[
        int, typer.Option(min=0, help="Most tool calls the input fuzzer may make in one run.")
    ] = 200,
    allow_tool: Annotated[
        list[str] | None,
        typer.Option(
            help="Also allow calling this tool in safe mode (repeatable). Safe mode "
            "otherwise calls only tools marked readOnlyHint."
        ),
    ] = None,
    suite: Annotated[
        list[str] | None,
        typer.Option(
            help="Run only this suite (repeatable): conformance, deprecation, failure, "
            "robustness, schema, security, transport."
        ),
    ] = None,
    judge: Annotated[
        JudgeChoice,
        typer.Option(
            help="Who decides borderline tool-poisoning signs: off (a person, from the report), "
            "mock (offline stand-in), claude (sends that text to the Claude API; needs "
            "ANTHROPIC_API_KEY)."
        ),
    ] = JudgeChoice.off,
    judge_model: Annotated[str, typer.Option(help="Claude model for --judge claude.")] = (
        DEFAULT_MODEL
    ),
    judge_budget_usd: Annotated[
        float, typer.Option(min=0.0, help="Hard cap in US dollars for --judge claude per run.")
    ] = DEFAULT_BUDGET_USD,
    pins: Annotated[
        Path | None,
        typer.Option(
            help="Pin file for tool definitions: written on the first run, compared on later "
            "runs (MCP-SEC-003). Delete it to accept new definitions."
        ),
    ] = None,
    report_file: Annotated[
        list[str] | None,
        typer.Option(
            "--report",
            help="Also write a report file, FORMAT=PATH (repeatable), e.g. sarif=results.sarif. "
            "Formats: " + ", ".join(sorted(WRITERS)) + ".",
        ),
    ] = None,
    sarif_location: Annotated[
        str | None,
        typer.Option(
            help="File (relative to this folder) that SARIF results point at. Default: the "
            "server's entry file from the command, else mcp-touchstone.toml or README.md."
        ),
    ] = None,
    output_format: Annotated[
        FormatChoice,
        typer.Option("--format", help="What to print on stdout: the terminal report, or JSON."),
    ] = FormatChoice.terminal,
    header: Annotated[
        list[str] | None,
        typer.Option(
            help='HTTP header sent with every request, e.g. "Authorization: Bearer ..." '
            "(repeatable; HTTP only)."
        ),
    ] = None,
) -> None:
    """Test one MCP server: `mcp-touchstone run -- npx my-server` or `--url http://.../mcp`."""
    console = Console(highlight=False)
    if bool(command) == bool(url):
        console.print("Give either a command after -- or --url, not both and not neither.")
        raise typer.Exit(2)
    official = None
    if with_official:
        if not url:
            console.print(
                "--with-official needs --url: the official suite tests HTTP servers only."
            )
            raise typer.Exit(2)
        if not i_own_this_server:
            console.print(
                "--with-official calls the server's tools, which may change data. "
                "Add --i-own-this-server if this is your own (test) server."
            )
            raise typer.Exit(2)
        official = OfficialOptions(package=official_package)
    try:
        select_checks(suite)
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(2) from None
    if mode is ModeChoice.sandbox and url:
        console.print(
            "--mode sandbox runs stdio servers only; for HTTP use --i-own-this-server "
            "on a server you own."
        )
        raise typer.Exit(2)
    try:
        reports = [parse_report_option(value) for value in report_file or []]
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(2) from None
    try:
        headers = parse_headers(header or [])
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(2) from None
    if headers and not url:
        console.print("--header applies to HTTP servers (--url) only.")
        raise typer.Exit(2)
    try:
        chosen_judge = make_judge(judge.value, model=judge_model, budget_usd=judge_budget_usd)
    except ValueError as exc:
        console.print(str(exc))
        raise typer.Exit(2) from None
    policy = ToolPolicy(mode=mode.value, allow=frozenset(allow_tool or ()), owner=i_own_this_server)
    sandbox = SandboxSpec(
        image=sandbox_image, mount=None if sandbox_mount == "none" else sandbox_mount
    )
    target = Target(command=list(command)) if command else Target(url=url, headers=headers)
    try:
        report = anyio.run(
            lambda: run_target(
                target,
                profile=profile.value,
                timeout=timeout,
                official=official,
                suites=suite,
                policy=policy,
                sandbox=sandbox,
                fuzz_budget=fuzz_budget,
                judge=chosen_judge,
                pins=pins,
            )
        )
    except RunFailed as exc:
        console.print(
            Text(f"Could not test {target.describe()}: {safe_text(exc)}", style="bold red")
        )
        for line in exc.evidence:
            console.print(Text(f"  • {safe_text(line)}"))
        if exc.stderr_tail.strip():
            console.print(Text("Last lines the server wrote to stderr:", style="bold"))
            for line in exc.stderr_tail.strip().splitlines()[-10:]:
                console.print(Text(f"  │ {safe_text(line)}", style="dim"))
        raise typer.Exit(2) from None
    report.source = sarif_location or default_source(list(command) if command else None)
    if output_format is FormatChoice.json:
        typer.echo(render_json(report), nl=False)
    else:
        render_terminal(report, console)
    try:
        write_reports(report, reports)
    except OSError as exc:
        console.print(Text(f"Could not write a report: {exc}", style="bold red"))
        raise typer.Exit(2) from None
    raise typer.Exit(report.exit_code(Severity[fail_on.value.upper()]))


@app.command("checks")
def list_checks(
    markdown: Annotated[
        Path | None, typer.Option(help="Write one Markdown page per check into this folder.")
    ] = None,
) -> None:
    """List every check with its id, eras and severity."""
    console = Console(highlight=False)
    if markdown is not None:
        written = write_docs(markdown)
        console.print(f"wrote {len(written)} pages to {markdown}")
        return
    for check in all_checks():
        eras = "+".join(sorted(era.value for era in check.eras))
        console.print(f"{check.id}  {check.severity.label:<8}  {eras:<13}  {check.title}")
