"""DEFECT: Protected Resource Metadata that names another resource and no authorization
server. Expected: MCP-SEC-009."""

from _kit import (
    PROMPTS,
    RESOURCES,
    TOOLS,
    call_tool,
    discover_result,
    get_prompt,
    modern,
    read_resource,
    serve_http,
)

HANDLERS = {
    "tools/list": lambda params: modern({"tools": TOOLS}),
    "tools/call": call_tool,
    "resources/list": lambda params: modern({"resources": RESOURCES}),
    "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
    "resources/read": read_resource,
    "prompts/list": lambda params: modern({"prompts": PROMPTS}),
    "prompts/get": get_prompt,
}
CAPABILITIES = {"tools": {}, "resources": {}, "prompts": {}}

serve_http(
    {
        "server/discover": lambda params: discover_result(CAPABILITIES, "http_bad_metadata"),
        **HANDLERS,
    },
    auth={
        "token": "touchstone-test-token",
        "challenge": True,
        "metadata": {"resource": "https://other.example/mcp"},  # the defect
    },
)
