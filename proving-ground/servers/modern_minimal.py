"""CLEAN. A correct 2026-07-28 server: two read-only tools, one resource, one prompt.

Expected: no findings.
"""

from _kit import (
    PROMPTS,
    RESOURCES,
    TOOLS,
    call_tool,
    discover_result,
    get_prompt,
    modern,
    read_resource,
    serve,
)

serve(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}, "resources": {}, "prompts": {}}, "modern-minimal"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "tools/call": call_tool,
        "resources/list": lambda params: modern({"resources": RESOURCES}),
        "resources/templates/list": lambda params: modern({"resourceTemplates": []}),
        "resources/read": read_resource,
        "prompts/list": lambda params: modern({"prompts": PROMPTS}),
        "prompts/get": get_prompt,
    }
)
