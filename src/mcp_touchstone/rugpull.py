"""Compare tool definitions over time: within a session, across a reconnect, against pins.

A client (or a person) approves a tool once, by its description and schema. A "rug pull" is a
server that changes the definition afterwards, so the approved tool quietly becomes another one.
Definitions are compared as canonical JSON (sorted keys, no ``_meta``), so a server that only
reorders its list or its keys has not changed anything. Pinning hashes across runs is the
trust-on-first-use idea from Trail of Bits' mcp-context-protector.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PINS_VERSION = 1


def canonical(tool: dict[str, Any]) -> str:
    """One stable string per definition; ``_meta`` is left out (it may carry per-call data)."""
    return json.dumps(
        {k: v for k, v in tool.items() if k != "_meta"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def tool_map(tools: list[Any]) -> dict[str, str]:
    """name → canonical definition (the first one, if a name repeats: MCP-CONF-010 reports that)."""
    found: dict[str, str] = {}
    for tool in tools:
        if isinstance(tool, dict) and isinstance(tool.get("name"), str):
            found.setdefault(tool["name"], canonical(tool))
    return found


def digest(definition: str) -> str:
    return "sha256:" + hashlib.sha256(definition.encode()).hexdigest()


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return text if len(text) <= 70 else text[:67] + "..."


def describe_change(before: str, after: str) -> str:
    """Which fields changed, with the old and new description when that is one of them."""
    old, new = json.loads(before), json.loads(after)
    keys = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    text = "changed: " + ", ".join(keys)
    if "description" in keys:
        text += (
            f"; description {_short(old.get('description'))!r} → {_short(new.get('description'))!r}"
        )
    return text


@dataclass
class Diff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: dict[str, str] = field(default_factory=dict)  # name → describe_change


def diff(before: dict[str, str], after: dict[str, str], *, complete: bool = True) -> Diff:
    """What changed from ``before`` to ``after``. ``complete=False`` (one page of a paginated
    list) only reports changed definitions, since missing tools may be on another page."""
    result = Diff()
    for name in sorted(set(before) & set(after)):
        if before[name] != after[name]:
            result.changed[name] = describe_change(before[name], after[name])
    if complete:
        result.added = sorted(set(after) - set(before))
        result.removed = sorted(set(before) - set(after))
    return result


def write_pins(path: Path, tools: dict[str, str]) -> None:
    pins = {
        "version": PINS_VERSION,
        "tools": {
            name: {"hash": digest(d), "definition": json.loads(d)} for name, d in tools.items()
        },
    }
    path.write_text(json.dumps(pins, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def read_pins(path: Path) -> dict[str, str]:
    """name → canonical definition from a pin file; ValueError if it is not one."""
    try:
        data = json.loads(path.read_text())
        entries = data["tools"]
        if data.get("version") != PINS_VERSION or not isinstance(entries, dict):
            raise ValueError("unknown pin file version")
        pinned = {name: canonical(entry["definition"]) for name, entry in entries.items()}
        for name, entry in entries.items():
            if digest(pinned[name]) != entry["hash"]:
                raise ValueError(f"pin for {name!r} does not match its own definition")
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} is not a mcp-touchstone pin file: {exc}") from exc
    return pinned
