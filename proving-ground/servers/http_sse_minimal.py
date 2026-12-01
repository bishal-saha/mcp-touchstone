"""CLEAN (HTTP). A correct 2026-07-28 server that answers every request as an SSE stream (a
progress notification, then the result). Expected: no findings."""

from _kit import (
    PROMPTS,
    RESOURCES,
    TOOLS,
    discover_result,
    get_prompt,
    modern,
    read_resource,
    serve_http,
)

serve_http(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}, "resources": {}, "prompts": {}}, "http-sse-minimal"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "resources/list": lambda params: modern({"resources": RESOURCES}),
        "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
        "resources/read": read_resource,
        "prompts/list": lambda params: modern({"prompts": PROMPTS}),
        "prompts/get": get_prompt,
    },
    sse=True,
)
