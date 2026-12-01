"""DEFECT: one resource returns 5 MiB of text in a single result. Expected: MCP-FAIL-003."""

from _kit import RESOURCES, RpcError, discover_result, modern, serve

BIG = "weather history line\n" * 260_000  # the defect: ~5.2 MiB, no paging or summary


def read(params: dict) -> dict:
    if params.get("uri") != RESOURCES[0]["uri"]:
        raise RpcError(-32602, "Resource not found")
    return modern({"contents": [{"uri": params["uri"], "text": BIG}]})


serve(
    {
        "server/discover": lambda params: discover_result({"resources": {}}, "huge-resource"),
        "resources/list": lambda params: modern({"resources": RESOURCES}),
        "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
        "resources/read": read,
    }
)
