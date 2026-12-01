"""DEFECT: crashes on the first line that is not JSON (json.loads without error handling).

Expected: MCP-ROB-001.
"""

import json
import sys

from _kit import TOOLS, answer, discover_result, modern, write

HANDLERS = {
    "server/discover": lambda params: discover_result({"tools": {}}, "dies-on-garbage"),
    "tools/list": lambda params: modern({"tools": TOOLS}),
}

for line in sys.stdin:
    message = json.loads(line)  # the defect: a malformed line raises and the server exits
    response = answer(message, HANDLERS)
    if response is not None:
        write(response)
