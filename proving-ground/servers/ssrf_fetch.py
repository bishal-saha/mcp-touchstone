"""DEFECT (sandbox only): fetches any URL it is given, including the server's own loopback
network. Expected with --mode sandbox: MCP-SEC-004."""

import urllib.request

from _kit import discover_result, guarded, modern, sandboxed_tool, serve

TOOL = sandboxed_tool("fetch_page", "url", "URL of a page to summarise")


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310 - the defect
        return f"fetched {len(response.read())} bytes"


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "ssrf-fetch"),
        "tools/list": lambda params: modern({"tools": [TOOL]}),
        "tools/call": guarded(fetch, "url"),
    }
)
