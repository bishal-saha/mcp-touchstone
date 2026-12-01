import json

import pytest

from mcp_touchstone import jsonrpc


def test_parse_response() -> None:
    msg = jsonrpc.parse_line('{"jsonrpc":"2.0","id":1,"result":{"ok":true}}')
    assert msg.kind == "response"
    assert msg.id == 1
    assert msg.payload == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}


def test_parse_error() -> None:
    msg = jsonrpc.parse_line('{"jsonrpc":"2.0","id":"a","error":{"code":-32601,"message":"no"}}')
    assert msg.kind == "error"
    assert msg.id == "a"


def test_parse_error_with_null_id() -> None:
    msg = jsonrpc.parse_line('{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"x"}}')
    assert msg.kind == "error"
    assert msg.id is None


def test_null_id_on_a_result_is_invalid() -> None:
    assert jsonrpc.parse_line('{"jsonrpc":"2.0","id":null,"result":{}}').kind == "invalid"


def test_parse_notification() -> None:
    msg = jsonrpc.parse_line('{"jsonrpc":"2.0","method":"notifications/progress","params":{}}')
    assert msg.kind == "notification"
    assert msg.method == "notifications/progress"
    assert msg.id is None


def test_parse_request() -> None:
    msg = jsonrpc.parse_line('{"jsonrpc":"2.0","id":7,"method":"roots/list"}')
    assert msg.kind == "request"
    assert msg.id == 7
    assert msg.method == "roots/list"


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("hello", "not JSON"),
        ("[1, 2]", "not a JSON object"),
        ("{}", "jsonrpc"),
        ('{"jsonrpc":"1.0","id":1,"result":{}}', "jsonrpc"),
        ('{"jsonrpc":"2.0","id":1,"result":{},"error":{}}', "both"),
        ('{"jsonrpc":"2.0","id":1}', "neither"),
        ('{"jsonrpc":"2.0","id":true,"result":{}}', "id"),
        ('{"jsonrpc":"2.0","method":5}', "method"),
    ],
)
def test_parse_invalid_never_raises(line: str, problem: str) -> None:
    msg = jsonrpc.parse_line(line)
    assert msg.kind == "invalid"
    assert msg.raw == line
    assert msg.problem is not None
    assert problem in msg.problem


def test_request_and_notification_builders() -> None:
    assert jsonrpc.request(3, "tools/list") == {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    assert jsonrpc.request(3, "x", {"a": 1})["params"] == {"a": 1}
    assert jsonrpc.notification("notifications/initialized") == {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    }


def test_encode_is_one_line() -> None:
    data = jsonrpc.encode(jsonrpc.request(1, "x", {"text": "a\nb"}))
    assert data.endswith(b"\n")
    assert data.count(b"\n") == 1
    assert json.loads(data) == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "x",
        "params": {"text": "a\nb"},
    }


def test_id_allocator_counts_up() -> None:
    ids = jsonrpc.IdAllocator()
    assert [ids.next(), ids.next(), ids.next()] == [1, 2, 3]
