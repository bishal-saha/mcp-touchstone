"""DEFECT: requests from any web page are served (no Origin check): with DNS rebinding a page
in the browser can drive this local server. Expected: MCP-SEC-006."""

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
        "server/discover": lambda params: discover_result(CAPABILITIES, "http_no_origin_check"),
        **HANDLERS,
    },
    check_origin=False,  # the defect
)
