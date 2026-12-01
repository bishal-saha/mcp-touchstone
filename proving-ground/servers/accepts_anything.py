"""DEFECT: the tool never validates its input and reports success for anything.

Expected: MCP-ROB-002 (accepted input its schema forbids). Servers MUST validate tool inputs.
"""

from _kit import TOOLS, discover_result, modern, serve, tool_result

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "accepts-anything"),
        "tools/list": lambda params: modern({"tools": TOOLS[:1]}),
        "tools/call": lambda params: tool_result("Sunny somewhere"),  # the defect
    }
)
