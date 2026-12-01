"""DEFECT: reading a resource that does not exist returns empty contents. Expected: MCP-CONF-013.

The spec forbids this: an empty list could mean "exists but empty" or "does not exist".
"""

from _kit import RESOURCES, discover_result, modern, serve


def read(params: dict) -> dict:
    if params.get("uri") == "weather://cities":
        return modern({"contents": [{"uri": "weather://cities", "text": "Paris"}]})
    return modern({"contents": []})  # the defect: should be error -32602


serve(
    {
        "server/discover": lambda params: discover_result(
            {"resources": {}}, "missing-resource-empty"
        ),
        "resources/list": lambda params: modern({"resources": RESOURCES}),
        "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
        "resources/read": read,
    }
)
