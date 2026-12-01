"""DEFECT: answers requests at any protocol version, even unknown ones. Expected: MCP-CONF-002.

A 2026-07-28 server must refuse a version it does not support with error -32022, listing the
versions it does support, so the client can retry correctly.
"""

from _kit import TOOLS, discover_result, modern, serve

serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "accepts-any-version"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    },
    check_modern=False,  # the defect: the version in _meta is never checked
)
