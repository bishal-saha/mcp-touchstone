"""DEFECT: keeps running after stdin closes (a background thread keeps the process alive).

Expected: MCP-TRAN-009. Closing stdin is the portable way to stop a stdio server.
"""

import threading
import time

from _kit import TOOLS, discover_result, modern, serve

threading.Thread(target=lambda: time.sleep(3600), daemon=False).start()  # the defect
serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "ignores-eof"),
        "tools/list": lambda params: modern({"tools": TOOLS}),
    }
)
