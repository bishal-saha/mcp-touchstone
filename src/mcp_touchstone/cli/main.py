"""The ``mcp-touchstone`` command (alias ``touchstone``).

Exit codes: 0 = no finding at or above ``--fail-on``; 1 = at least one, or a check crashed; 2 = the
run could not get as far as the checks (bad arguments, server would not start, no MCP era agreed).
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import anyio
import typer
from rich.console import Console
from rich.text import Text

from mcp_touchstone import __version__
from mcp_touchstone.checks import Severity, all_checks, select_checks
from mcp_touchstone.config import Config, ConfigError, find_config, load_config
from mcp_touchstone.docs import write_docs
from mcp_touchstone.judge import DEFAULT_BUDGET_USD, DEFAULT_MODEL, make_judge
from mcp_touchstone.official import OFFICIAL_PACKAGE
from mcp_touchstone.report import OfficialOptions, RunFailed, Target, apply_ignores, run_target
from mcp_touchstone.report.baseline import apply_baseline, read_baseline
from mcp_touchstone.report.baseline import write_baseline as write_baseline_file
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


DEFAULTS: dict[str, Any] = {
    "profile": "auto",
    "timeout": 10.0,
    "fail_on": "high",
    "mode": "safe",
    "allow_tools": [],
    "suites": [],
    "fuzz_budget": 200,
    "judge": "off",
    "judge_model": DEFAULT_MODEL,
    "judge_budget_usd": DEFAULT_BUDGET_USD,
    "pins": None,
    "baseline": None,
    "sandbox_image": None,
    "sandbox_mount": ".",
    "sarif_location": None,
    "headers": {},
    "reports": {},
}


def resolve(given: dict[str, Any], config: Config) -> dict[str, Any]:
    """Command line > config file > defaults. ``given`` holds only what was typed (no Nones)."""
    settings = {**DEFAULTS, **config.run}
    if "command" in given or "url" in given:  # a target on the command line replaces the file's
        settings.pop("command", None)
        settings.pop("url", None)
    for key, value in given.items():
        if key == "headers":
            # header names are case-insensitive: the command line replaces the file's
            typed = {name.lower() for name in value}
            kept = {k: v for k, v in settings["headers"].items() if k.lower() not in typed}
            settings["headers"] = {**kept, **value}
        elif key == "reports":
            settings["reports"] = {**settings["reports"], **value}
        else:
            settings[key] = value
    return settings


class UsageError(Exception):
    """Bad arguments or settings: exit code 2 with this message."""


@app.command()
def run(
    command: Annotated[
        list[str] | None,
        typer.Argument(help="Command that starts a stdio server; put it after --"),
    ] = None,
    url: Annotated[str | None, typer.Option(help="URL of a Streamable HTTP server.")] = None,
    config_file: Annotated[
        Path | None,
        typer.Option(
            "--config",
            help="Config file (default: ./mcp-touchstone.toml if it exists). The command line "
            "wins over it.",
        ),
    ] = None,
    no_config: Annotated[
        bool, typer.Option(help="Ignore ./mcp-touchstone.toml even if it exists.")
    ] = False,
    profile: Annotated[
        ProfileChoice | None,
        typer.Option(help="Spec era: detect it (auto, default), or force modern or legacy."),
    ] = None,
    timeout: Annotated[
        float | None, typer.Option(min=0.1, help="Seconds to wait for each reply (default 10).")
    ] = None,
    fail_on: Annotated[
        SeverityChoice | None,
        typer.Option(help="Exit 1 if any open finding is at least this severe (default high)."),
    ] = None,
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
        ModeChoice | None,
        typer.Option(
            help="safe (default): call only read-only tools. sandbox: run a stdio server in "
            "Docker (no network, read-only) and allow every tool."
        ),
    ] = None,
    sandbox_image: Annotated[
        str | None,
        typer.Option(help="Docker image for --mode sandbox (default: from the command)."),
    ] = None,
    sandbox_mount: Annotated[
        str | None,
        typer.Option(
            help="Folder mounted read-only at /work in the sandbox (default .), or 'none'."
        ),
    ] = None,
    fuzz_budget: Annotated[
        int | None,
        typer.Option(min=0, help="Most tool calls the input fuzzer may make in one run (200)."),
    ] = None,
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
        JudgeChoice | None,
        typer.Option(
            help="Who decides borderline tool-poisoning signs: off (default: a person, from the "
            "report), mock (offline stand-in), claude (sends that text to the Claude API; needs "
            "ANTHROPIC_API_KEY)."
        ),
    ] = None,
    judge_model: Annotated[
        str | None, typer.Option(help=f"Claude model for --judge claude ({DEFAULT_MODEL}).")
    ] = None,
    judge_budget_usd: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            help=f"Hard cap in US dollars for --judge claude per run ({DEFAULT_BUDGET_USD}).",
        ),
    ] = None,
    pins: Annotated[
        Path | None,
        typer.Option(
            help="Pin file for tool definitions: written on the first run, compared on later "
            "runs (MCP-SEC-003). Delete it to accept new definitions."
        ),
    ] = None,
    baseline: Annotated[
        Path | None,
        typer.Option(
            help="Baseline file: its findings are known and do not fail the run; new ones do; "
            "entries that are fixed now are stale and fail it."
        ),
    ] = None,
    write_baseline: Annotated[
        Path | None,
        typer.Option(help="Write today's open findings to this baseline file (adoption)."),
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
    """Test one MCP server: `mcp-touchstone run -- npx my-server` or `--url http://.../mcp`,
    or just `mcp-touchstone run` with the target in mcp-touchstone.toml."""
    # With --format json, stdout carries only the JSON: every message goes to stderr.
    console = Console(highlight=False, stderr=output_format is FormatChoice.json)
    try:
        config = Config()
        if no_config and config_file is not None:
            raise UsageError("--config and --no-config contradict each other.")
        path = None if no_config else find_config(config_file)
        if path is not None:
            config = load_config(path)
        given: dict[str, Any] = {
            key: value
            for key, value in {
                "command": list(command) if command else None,
                "url": url,
                "profile": profile.value if profile else None,
                "timeout": timeout,
                "fail_on": fail_on.value if fail_on else None,
                "mode": mode.value if mode else None,
                "allow_tools": allow_tool or None,
                "suites": suite or None,
                "fuzz_budget": fuzz_budget,
                "judge": judge.value if judge else None,
                "judge_model": judge_model,
                "judge_budget_usd": judge_budget_usd,
                "pins": str(pins) if pins else None,
                "baseline": str(baseline) if baseline else None,
                "sandbox_image": sandbox_image,
                "sandbox_mount": sandbox_mount,
                "sarif_location": sarif_location,
                "headers": parse_headers(header) if header else None,
                "reports": dict(parse_report_option(v) for v in report_file)
                if report_file
                else None,
            }.items()
            if value is not None
        }
        settings = resolve(given, config)
        prepared = _prepare(settings, with_official, i_own_this_server, official_package)
        known = read_baseline(Path(settings["baseline"])) if settings["baseline"] else None
    except (ConfigError, UsageError, ValueError) as exc:
        console.print(str(exc), markup=False, highlight=False)
        raise typer.Exit(2) from None
    target, run_options, reports = prepared
    try:
        report = anyio.run(lambda: run_target(target, **run_options))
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
    apply_ignores(report, config.ignores)
    if write_baseline is not None:
        count = write_baseline_file(report, write_baseline)
        console.print(
            Text(f"Wrote {count} finding(s) to the baseline {write_baseline}", style="bold")
        )
        known = read_baseline(write_baseline)
    if known is not None:
        apply_baseline(report, known)
    report.source = settings["sarif_location"] or default_source(target.command)
    if output_format is FormatChoice.json:
        typer.echo(render_json(report), nl=False)
    else:
        render_terminal(report, console)
    try:
        write_reports(report, reports)
    except OSError as exc:
        console.print(Text(f"Could not write a report: {exc}", style="bold red"))
        raise typer.Exit(2) from None
    raise typer.Exit(report.exit_code(Severity[settings["fail_on"].upper()]))


def _prepare(
    settings: dict[str, Any], with_official: bool, owner: bool, official_package: str
) -> tuple[Target, dict[str, Any], list[tuple[str, Path]]]:
    """Check the resolved settings and turn them into run_target's arguments."""
    command, url = settings.get("command"), settings.get("url")
    if bool(command) == bool(url):
        raise UsageError(
            "Give either a command after -- or --url (or command/url in mcp-touchstone.toml), "
            "not both and not neither."
        )
    official = None
    if with_official:
        if not url:
            raise UsageError(
                "--with-official needs --url: the official suite tests HTTP servers only."
            )
        if not owner:
            raise UsageError(
                "--with-official calls the server's tools, which may change data. "
                "Add --i-own-this-server if this is your own (test) server."
            )
        official = OfficialOptions(package=official_package)
    select_checks(settings["suites"])  # unknown suite names raise ValueError
    if settings["mode"] == "sandbox" and url:
        raise UsageError(
            "--mode sandbox runs stdio servers only; for HTTP use --i-own-this-server "
            "on a server you own."
        )
    if settings["headers"] and not url:
        raise UsageError("--header (and [run] headers) apply to HTTP servers (--url) only.")
    reports = []
    for kind, path in settings["reports"].items():
        reports.append(parse_report_option(f"{kind}={path}"))
    chosen_judge = make_judge(
        settings["judge"], model=settings["judge_model"], budget_usd=settings["judge_budget_usd"]
    )
    policy = ToolPolicy(
        mode=settings["mode"], allow=frozenset(settings["allow_tools"]), owner=owner
    )
    mount = settings["sandbox_mount"]
    sandbox = SandboxSpec(image=settings["sandbox_image"], mount=None if mount == "none" else mount)
    target = (
        Target(command=list(command))
        if command
        else Target(url=url, headers=dict(settings["headers"]) or None)
    )
    options = {
        "profile": settings["profile"],
        "timeout": float(settings["timeout"]),
        "official": official,
        "suites": settings["suites"] or None,
        "policy": policy,
        "sandbox": sandbox,
        "fuzz_budget": settings["fuzz_budget"],
        "judge": chosen_judge,
        "pins": Path(settings["pins"]) if settings["pins"] else None,
    }
    return target, options, reports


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
