"""DEFECT: writes a log line to stdout. Expected: MCP-TRAN-001.

The spec says a stdio server MUST NOT write anything to stdout that is not an MCP message.
This is the most common real-world mistake: a print() or a logger left on stdout.
"""

from _kit import TOOLS, discover_result, modern, serve

print("INFO  weather server starting on stdio", flush=True)  # the defect
serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "noisy-stdout"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
