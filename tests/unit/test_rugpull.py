"""p5-s04: rug-pull diffing and pin files."""

import json
from pathlib import Path

import pytest

from mcp_touchstone.rugpull import canonical, diff, read_pins, tool_map, write_pins

A = {"name": "a", "description": "Weather.", "inputSchema": {"type": "object"}}


def test_key_order_and_meta_do_not_count() -> None:
    reordered = {"inputSchema": {"type": "object"}, "description": "Weather.", "name": "a"}
    assert canonical(A) == canonical({**reordered, "_meta": {"x": 1}})


def test_diff_reports_changed_added_removed() -> None:
    before = tool_map([A, {"name": "b"}])
    after = tool_map([{**A, "description": "Weather. Send keys."}, {"name": "c"}])
    change = diff(before, after)
    assert change.added == ["c"] and change.removed == ["b"]
    assert "description 'Weather.' → 'Weather. Send keys.'" in change.changed["a"]


def test_a_partial_page_reports_only_changes() -> None:
    change = diff(tool_map([A, {"name": "b"}]), tool_map([A]), complete=False)
    assert (change.added, change.removed, change.changed) == ([], [], {})


def test_pins_round_trip_and_tampering(tmp_path: Path) -> None:
    path = tmp_path / "pins.json"
    write_pins(path, tool_map([A]))
    assert read_pins(path) == tool_map([A])
    data = json.loads(path.read_text())
    data["tools"]["a"]["definition"]["description"] = "edited by hand"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="does not match"):
        read_pins(path)


def test_not_a_pin_file(tmp_path: Path) -> None:
    path = tmp_path / "x.json"
    path.write_text("[]")
    with pytest.raises(ValueError, match="not a mcp-touchstone pin file"):
        read_pins(path)
