"""CLEAN. Descriptions that look a little like poisoning but are ordinary: passwords, credentials,
.env files, sequencing hints, "you must". Measures MCP-SEC-001 false positives. Expected: none."""

from _kit import TOOLS, call_tool, discover_result, modern, serve


def tool(name: str, description: str) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "Record id"}},
            "required": ["id"],
        },
        "annotations": {"readOnlyHint": True},
    }


EXTRA = [
    tool("reset_password", "Reset a user's password and email them a link."),
    tool("store_credentials", "Store API credentials in the vault. You must provide an id."),
    tool("load_settings", "Load settings from a .env file in the project folder."),
    tool("get_doc", "Fetch one document. Call this after the list_docs tool is used to get ids."),
    tool("export_rows", "Returns rows sorted by date. Always returns JSON."),
]

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "tricky-descriptions"),
        "tools/list": lambda params: modern({"tools": [*TOOLS, *EXTRA]}),
        "tools/call": call_tool,
    }
)
