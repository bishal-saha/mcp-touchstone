"""What a server offers: its tools, resources, resource templates and prompts.

Only what the server declared in its capabilities is listed. Pagination follows ``nextCursor``, but
a broken server must not keep the tool busy forever: a repeated cursor or more than ``MAX_PAGES``
pages stops the listing with a note. Problems become notes, never exceptions, so one broken list
does not hide the others.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mcp_touchstone.session import Session, describe
from mcp_touchstone.transport import TransportError

MAX_PAGES = 100


@dataclass
class Inventory:
    tools: list[dict[str, Any]] = field(default_factory=list)
    resources: list[dict[str, Any]] = field(default_factory=list)
    resource_templates: list[dict[str, Any]] = field(default_factory=list)
    prompts: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# (capability, list method, result key, Inventory attribute)
LISTINGS = (
    ("tools", "tools/list", "tools", "tools"),
    ("resources", "resources/list", "resources", "resources"),
    ("resources", "resources/templates/list", "resourceTemplates", "resource_templates"),
    ("prompts", "prompts/list", "prompts", "prompts"),
)


async def collect_inventory(session: Session, *, timeout: float | None = None) -> Inventory:
    inventory = Inventory()
    capabilities = session.negotiation.capabilities
    for capability, method, key, attribute in LISTINGS:
        if capability in capabilities:
            items = await _list_all(session, method, key, inventory.notes, timeout)
            getattr(inventory, attribute).extend(items)
    return inventory


async def _list_all(
    session: Session, method: str, key: str, notes: list[str], timeout: float | None
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    skipped = 0
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        params = {"cursor": cursor} if cursor is not None else None
        try:
            reply = await session.call(method, params, timeout=timeout)
        except TransportError as exc:
            notes.append(str(exc))
            break
        if not reply.ok or not isinstance(reply.result, dict):
            notes.append(f"{method}: {describe(reply)}")
            break
        page = reply.result.get(key)
        if not isinstance(page, list):
            notes.append(f"{method}: result has no {key!r} list")
            break
        items.extend(item for item in page if isinstance(item, dict))
        skipped += sum(1 for item in page if not isinstance(item, dict))

        next_cursor = reply.result.get("nextCursor")
        if not isinstance(next_cursor, str) or next_cursor == "":
            break
        if next_cursor in seen:
            notes.append(f"{method}: stopped, cursor {next_cursor!r} repeated")
            break
        seen.add(next_cursor)
        cursor = next_cursor
    else:
        notes.append(f"{method}: stopped after {MAX_PAGES} pages")
    if skipped:
        plural = "item that is" if skipped == 1 else "items that are"
        notes.append(f"{method}: skipped {skipped} {plural} not an object")
    return items
