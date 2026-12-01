"""DEFECT: requests that arrive while the server is busy are silently dropped.

Expected: MCP-FAIL-002. Sequential clients never notice; an agent that lists tools while a call is
running waits forever.
"""

import json
import os
import select
import time

from _kit import TOOLS, answer, discover_result, modern, write

HANDLERS = {
    "server/discover": lambda params: discover_result({"tools": {}}, "drops-concurrent"),
    "tools/list": lambda params: modern({"tools": TOOLS}),
}
buffer = b""
while True:
    chunk = os.read(0, 65536)
    if not chunk:
        break
    buffer += chunk
    if b"\n" not in buffer:
        continue
    line, _, buffer = buffer.partition(b"\n")
    try:
        message = json.loads(line)
    except ValueError:
        message = None
    response = answer(message, HANDLERS)
    time.sleep(0.02)  # "busy" handling the request
    if select.select([0], [], [], 0)[0] or buffer:  # the defect: whatever queued up is thrown away
        buffer = b""
        while select.select([0], [], [], 0)[0]:
            if not os.read(0, 65536):
                break
    if response is not None:
        write(response)
