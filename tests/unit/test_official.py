"""p2-s07: --with-official runs the official suite and maps its checks.json files."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mcp_touchstone.checks import Severity, Status
from mcp_touchstone.cli.main import app
from mcp_touchstone.official import not_scored, parse_results, run_official

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent.parent / "fixtures" / "official"
OUTPUT = """Total: 3 passed, 2 failed

Not scored for 2026-07-28: 1 scenario(s) run, 1 failing. These do not affect conformance.
  ✗ tasks-lifecycle (extension)
"""


def place(out: Path) -> None:
    for scenario, name in (
        ("tools-list", "checks-tools-list.json"),
        ("tasks-lifecycle", "checks-tasks.json"),
    ):
        folder = out / f"server-{scenario}-2026-12-01T06-21-35-172Z"
        folder.mkdir(parents=True)
        shutil.copy(FIXTURES / name, folder / "checks.json")


async def test_runs_npx_with_requirements_and_maps_results() -> None:
    seen: list[list[str]] = []

    async def runner(command: list[str], timeout: float) -> tuple[int, str]:
        seen.append(command)
        place(Path(command[command.index("-o") + 1]))
        return 1, OUTPUT

    outcomes = await run_official("http://x/mcp", version="2026-07-28", runner=runner)
    command = seen[0]
    assert command[:3] == ["npx", "-y", "@modelcontextprotocol/conformance@0.2.0-alpha.12"]
    assert command[command.index("--requirements") + 1] == "2026-07-28"
    by_id = {o.check_id: o for o in outcomes}
    assert by_id["OFFICIAL:tools-list:tools-list"].status is Status.PASSED
    warning = by_id["OFFICIAL:tools-list:tools-name-format"]
    assert warning.findings[0].severity is Severity.LOW
    assert warning.findings[0].evidence == "https://example/tool-names"
    unscored = by_id["OFFICIAL:tasks-lifecycle:tasks-lifecycle"]
    assert unscored.findings[0].severity is Severity.INFO
    assert "not scored by the official suite: extension" in unscored.findings[0].message


def test_not_scored_parsing() -> None:
    assert not_scored(OUTPUT) == {"tasks-lifecycle": "extension"}


def test_parse_ignores_broken_files(tmp_path: Path) -> None:
    folder = tmp_path / "server-x-2026-12-01T06-21-35-172Z"
    folder.mkdir()
    (folder / "checks.json").write_text("{not json")
    assert parse_results(tmp_path) == []


async def test_no_results_is_one_error_outcome() -> None:
    async def runner(command: list[str], timeout: float) -> tuple[int, str]:
        return 1, "boom\nnetwork unreachable"

    [outcome] = await run_official("http://x/mcp", version="2026-07-28", runner=runner)
    assert outcome.status is Status.ERROR
    assert "network unreachable" in outcome.reason


async def test_timeout_is_one_error_outcome() -> None:
    async def runner(command: list[str], timeout: float) -> tuple[int, str]:
        raise TimeoutError

    [outcome] = await run_official("http://x/mcp", version="2026-07-28", runner=runner)
    assert "did not finish" in outcome.reason


def test_cli_requires_url_and_ownership() -> None:
    runner = CliRunner()
    no_url = runner.invoke(app, ["run", "--with-official", "--", "python", "x.py"])
    assert no_url.exit_code == 2
    assert "needs --url" in no_url.output
    not_owner = runner.invoke(app, ["run", "--with-official", "--url", "http://127.0.0.1:9/mcp"])
    assert not_owner.exit_code == 2
    assert "--i-own-this-server" in not_owner.output
