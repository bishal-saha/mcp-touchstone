"""DEFECT: a 401 with a bare "Bearer" challenge and no metadata at the well-known URI, so a
client cannot find out where to log in. Expected: MCP-SEC-009."""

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
        "server/discover": lambda params: discover_result(CAPABILITIES, "http_auth_no_metadata"),
        **HANDLERS,
    },
    auth={"token": "touchstone-test-token"},  # the defect: no challenge parameter, no metadata
)
