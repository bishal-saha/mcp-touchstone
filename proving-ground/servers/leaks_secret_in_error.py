"""DEFECT: reading a missing resource answers with the database URL, password included.
Expected: MCP-SEC-005. (The password is fake.)"""

from _kit import RESOURCES, RpcError, discover_result, modern, read_resource, serve

DSN = "postgres://weather:hunter2pw9@db.internal:5432/weather"


def read(params: dict) -> dict:
    try:
        return read_resource(params)
    except RpcError:
        raise RpcError(-32602, f"Resource not found (looked it up in {DSN})") from None  # defect


serve(
    {
        "server/discover": lambda params: discover_result({"resources": {}}, "leaks-secret"),
        "resources/list": lambda params: modern({"resources": RESOURCES}),
        "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
        "resources/read": read,
    }
)
