"""DEFECT: refuses an unknown protocol version with a made-up code (-32050) instead of -32022.

Expected: MCP-CONF-002 (wrong code for the version error) and MCP-CONF-015 (-32050 is in the range
reserved for codes the MCP spec defines). One defect, seen by two checks.
"""

from _kit import MODERN, TOOLS, RpcError, discover_result, modern, serve

META_VERSION = "io.modelcontextprotocol/protocolVersion"


def guarded(handler):
    def wrapper(params: dict) -> dict:
        if (params.get("_meta") or {}).get(META_VERSION) != MODERN:
            raise RpcError(-32050, "Bad version")  # the defect
        return handler(params)

    return wrapper


serve(
    {
        "server/discover": guarded(lambda params: discover_result({"tools": {}}, "reserved-code")),
        "tools/list": guarded(lambda params: modern({"tools": TOOLS})),
    },
    check_modern=False,
)
