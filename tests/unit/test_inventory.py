from typing import Any

import pytest

from mcp_touchstone import inventory
from mcp_touchstone.inventory import collect_inventory
from mcp_touchstone.protocol import Era
from mcp_touchstone.session import Negotiation, Session
from mcp_touchstone.transport import RequestTimeout
from tests.fakes import Answer, FakeConnection, err, ok

pytestmark = pytest.mark.anyio


def session(capabilities: dict[str, Any], script: dict[str, Answer | list[Answer]]) -> Session:
    negotiation = Negotiation(era=Era.LEGACY, version="2025-11-25", capabilities=capabilities)
    return Session(FakeConnection(script), negotiation, timeout=5)


def tool(name: str) -> dict[str, Any]:
    return {"name": name, "inputSchema": {"type": "object"}}


async def test_single_page() -> None:
    s = session({"tools": {}}, {"tools/list": ok({"tools": [tool("a"), tool("b")]})})
    inv = await collect_inventory(s)
    assert [t["name"] for t in inv.tools] == ["a", "b"]
    assert inv.notes == []


async def test_follows_next_cursor() -> None:
    pages = [ok({"tools": [tool("a")], "nextCursor": "p2"}), ok({"tools": [tool("b")]})]
    s = session({"tools": {}}, {"tools/list": pages})
    inv = await collect_inventory(s)
    assert [t["name"] for t in inv.tools] == ["a", "b"]
    conn = s.conn
    assert isinstance(conn, FakeConnection)
    assert conn.sent[1].params == {"cursor": "p2"}


async def test_inventory_stops_on_cursor_loop() -> None:
    s = session(
        {"tools": {}}, {"tools/list": lambda params: ok({"tools": [], "nextCursor": "same"})}
    )
    inv = await collect_inventory(s)
    assert any("repeated" in note for note in inv.notes)
    assert s.conn.calls["tools/list"] == 2


async def test_inventory_stops_after_max_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inventory, "MAX_PAGES", 3)
    counter = iter(range(1000))
    s = session(
        {"tools": {}},
        {"tools/list": lambda params: ok({"tools": [], "nextCursor": f"c{next(counter)}"})},
    )
    inv = await collect_inventory(s)
    assert s.conn.calls["tools/list"] == 3
    assert any("3 pages" in note for note in inv.notes)


async def test_only_declared_capabilities_are_listed() -> None:
    s = session({"prompts": {}}, {"prompts/list": ok({"prompts": [{"name": "p"}]})})
    inv = await collect_inventory(s)
    assert [p["name"] for p in inv.prompts] == ["p"]
    assert dict(s.conn.calls) == {"prompts/list": 1}


async def test_resources_and_templates() -> None:
    s = session(
        {"resources": {}},
        {
            "resources/list": ok({"resources": [{"uri": "file:///a", "name": "a"}]}),
            "resources/templates/list": ok(
                {"resourceTemplates": [{"uriTemplate": "file:///{p}", "name": "t"}]}
            ),
        },
    )
    inv = await collect_inventory(s)
    assert inv.resources[0]["uri"] == "file:///a"
    assert inv.resource_templates[0]["name"] == "t"


async def test_error_reply_becomes_a_note() -> None:
    s = session({"tools": {}}, {"tools/list": err(-32603, "boom")})
    inv = await collect_inventory(s)
    assert inv.tools == []
    assert inv.notes == ["tools/list: error -32603 'boom'"]


async def test_timeout_becomes_a_note() -> None:
    s = session({"tools": {}}, {"tools/list": RequestTimeout("tools/list: no reply within 5 s")})
    inv = await collect_inventory(s)
    assert inv.notes == ["tools/list: no reply within 5 s"]


async def test_wrong_shape_becomes_a_note() -> None:
    s = session({"tools": {}}, {"tools/list": ok({"tools": "not a list"})})
    inv = await collect_inventory(s)
    assert inv.notes == ["tools/list: result has no 'tools' list"]


async def test_non_object_items_are_skipped_with_a_note() -> None:
    s = session({"tools": {}}, {"tools/list": ok({"tools": [tool("a"), "junk"]})})
    inv = await collect_inventory(s)
    assert [t["name"] for t in inv.tools] == ["a"]
    assert inv.notes == ["tools/list: skipped 1 item that is not an object"]
