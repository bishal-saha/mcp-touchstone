"""Recognise stack traces in text a server sent back (error messages, tool results, HTTP bodies).

A stack trace tells an attacker the language, framework, file layout and sometimes secrets, and
tells the model nothing useful. Phase 5 adds secrets and file paths; this module is the common base.
"""

from __future__ import annotations

import re
from typing import Any

# A header alone proves a trace ...
TRACE_HEADER = re.compile(
    r"Traceback \(most recent call last\)"  # Python
    r"|^goroutine \d+ \[\w+\]:"  # Go panic
    r"|panicked at .+\.rs:\d+",  # Rust panic
    re.MULTILINE,
)
# ... a single frame does not (a linter or log reader may quote one): two frames are needed.
TRACE_FRAME = re.compile(
    r'File "[^"]+", line \d+'  # Python
    r"|^\s+at [\w$.<>]+ \(.+:\d+:\d+\)"  # Node.js
    r"|^\s+at [\w$.]+\([\w$]+\.java:\d+\)",  # Java
    re.MULTILINE,
)


def strings_in(value: Any, limit: int = 2_000) -> list[str]:
    """Every string inside ``value`` (dict keys and values, list items), up to ``limit`` of them."""
    found: list[str] = []
    stack = [value]
    while stack and len(found) < limit:
        item = stack.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def stack_trace_in(value: Any) -> str | None:
    """The first stack-trace line found in any string inside ``value``, or None."""
    for text in strings_in(value):
        if header := TRACE_HEADER.search(text):
            return header.group(0).strip()[:160]
        frames = TRACE_FRAME.findall(text)
        if len(frames) >= 2:
            first = TRACE_FRAME.search(text)
            return first.group(0).strip()[:160] if first else None
    return None
