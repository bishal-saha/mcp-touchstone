"""DEFECT: reads requests but never answers. Expected: no era can be agreed (exit code 2).

Must not hang mcp-touchstone: every request has a timeout.
"""

import sys

for _line in sys.stdin:
    pass
