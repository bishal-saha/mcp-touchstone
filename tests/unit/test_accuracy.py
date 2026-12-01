"""p7-s01: the proving-ground scorecard."""

import pytest

from mcp_touchstone.accuracy import (
    END,
    START,
    Scorecard,
    ServerResult,
    full_markdown,
    replace_block,
    summary_markdown,
)


def card() -> Scorecard:
    return Scorecard(
        [
            ServerResult("leaks", {"MCP-SEC-005"}, {"MCP-SEC-005"}),
            ServerResult("two", {"MCP-A-001", "MCP-B-001"}, {"MCP-A-001", "MCP-C-001"}),
            ServerResult("clean_ok", set(), set()),
            ServerResult("clean_noisy", set(), {"MCP-X-001"}),
            ServerResult("silent", {"negotiation_error"}, {"negotiation_error"}),
            ServerResult("canary", {"MCP-SEC-004"}, set(), mode="sandbox", skipped="no Docker"),
        ]
    )


def test_totals() -> None:
    assert card().totals() == {
        "servers": 5,
        "defect_servers": 3,
        "clean_servers": 2,
        "planted": 4,
        "detected": 3,
        "missed": 1,
        "false_alarms_clean": 1,
        "clean_with_alarm": 1,
        "extra_on_defect": 1,
        "other_problems": 0,
        "skipped": 1,
    }


def test_era_and_skip_mismatches_are_counted() -> None:
    card = Scorecard([ServerResult("x", set(), set(), problems=["era legacy, expected modern"])])
    assert card.totals()["other_problems"] == 1
    assert "**mismatch**" in full_markdown(card, version="0.1.0", date="2026-12-01")


def test_summary_and_full_table() -> None:
    summary = summary_markdown(card(), version="0.1.0", date="2026-12-01")
    assert "**3 of 4** (75.0%)" in summary and "**1 of 2**" in summary
    assert "Servers not run | 1" in summary
    full = full_markdown(card(), version="0.1.0", date="2026-12-01")
    assert (
        "| `two` | safe | MCP-A-001, MCP-B-001 | **missed** | "
        "missed: MCP-B-001; unexpected: MCP-C-001 |" in full
    )
    assert "| `clean_noisy` | safe | none | **false alarm** | unexpected: MCP-X-001 |" in full
    assert "not run: no Docker" in full
    assert "[full table]" not in full


def test_replace_block() -> None:
    text = f"intro\n{START}\nold\n{END}\nrest"
    assert replace_block(text, "new\n") == f"intro\n{START}\nnew\n{END}\nrest"
    with pytest.raises(ValueError):
        replace_block("no markers", "x")
