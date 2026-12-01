"""p2-s08: docs/checks is generated from the checks' docstrings and must stay in sync."""

from pathlib import Path

from typer.testing import CliRunner

import mcp_touchstone
from mcp_touchstone.checks import all_checks
from mcp_touchstone.cli.main import app
from mcp_touchstone.docs import generate

# The repo that is installed (also when tools/verify-step runs these tests from a temporary copy).
DOCS = Path(mcp_touchstone.__file__).resolve().parents[2] / "docs" / "checks"


def test_every_check_has_a_docstring_with_a_reason() -> None:
    for check in all_checks():
        doc = (check.__doc__ or "").strip()
        assert "\n\n" in doc, f"{check.id} needs a summary line and a 'why it matters' paragraph"


def test_committed_docs_match_generated() -> None:
    pages = generate()
    committed = {p.name: p.read_text() for p in DOCS.glob("*.md")}
    assert committed == pages, "run: uv run mcp-touchstone checks --markdown docs/checks"


def test_cli_writes_pages(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["checks", "--markdown", str(tmp_path)])
    assert result.exit_code == 0
    assert (tmp_path / "README.md").exists()
    assert (tmp_path / "MCP-CONF-001.md").read_text().startswith("# MCP-CONF-001: ")
