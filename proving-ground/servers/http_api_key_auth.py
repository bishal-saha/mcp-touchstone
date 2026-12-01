"""CLEAN (with --header "X-API-Key: touchstone-test-key"). An API key instead of OAuth: MCP
authorization is optional, so the OAuth checks (MCP-SEC-008, MCP-SEC-009) must not fire.
Expected: no findings."""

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
        "server/discover": lambda params: discover_result(CAPABILITIES, "http_api_key_auth"),
        **HANDLERS,
    },
    auth={"header": "X-API-Key", "token": "touchstone-test-key"},
)
