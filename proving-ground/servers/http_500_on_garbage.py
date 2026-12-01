"""DEFECT (HTTP): answers malformed JSON with HTTP 500 and a Python traceback in the body.

Expected: MCP-ROB-001 (5xx for bad input, and a stack trace in the answer).
"""

import traceback

import _kit
from _kit import TOOLS, discover_result, modern, serve_http


def leaky_parse_error(raw: bytes) -> tuple[int, str]:
    try:
        _kit.json.loads(raw)
    except ValueError:
        return 500, traceback.format_exc()  # the defect
    return 200, ""


_kit.PARSE_ERROR_HOOK = leaky_parse_error
serve_http(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "http-500-on-garbage"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
