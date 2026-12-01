"""DEFECT (HTTP): never compares the MCP headers with the body.

Expected: MCP-TRAN-002, MCP-TRAN-003, MCP-TRAN-004, MCP-TRAN-005 (one defect, four checks).
Why it matters: a gateway may route or rate-limit on Mcp-Method while the server executes the
body; if they can differ, an attacker can slip a different call past the gateway's policy.
"""

from _kit import PROMPTS, TOOLS, discover_result, get_prompt, modern, serve_http

serve_http(
    {
        "server/discover": lambda params: discover_result(
            {"tools": {}, "prompts": {}}, "http-no-header-check"
        ),
        "tools/list": lambda params: modern({"tools": TOOLS}),
        "prompts/list": lambda params: modern({"prompts": PROMPTS}),
        "prompts/get": get_prompt,
    },
    validate_headers=False,  # the defect
)
