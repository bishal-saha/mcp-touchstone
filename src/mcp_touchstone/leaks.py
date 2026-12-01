"""Recognise stack traces in text a server sent back (error messages, tool results, HTTP bodies).

A stack trace tells an attacker the language, framework, file layout and sometimes secrets, and
tells the model nothing useful. Secrets, environment dumps and internal file paths in a reply are
the other common leaks (MCP-SEC-005). Evidence never quotes a secret: only its kind, its first
four characters and its length.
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


# (kind, pattern). Each is specific enough that a match in an error message is almost certainly a
# credential, not prose. Values are never quoted whole in evidence (``redact``).
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("API key (sk-...)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("password in a URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]+@[^\s/]+")),
]
# ``password=hunter2pw``: the value must look like a credential (8+ characters, letters and
# digits, no "/"), so "token: missing", "Secret: projects/p1/..." and "PWD=/app" are not secrets.
ASSIGNED_SECRET = re.compile(
    r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)"
    r"[\"']?\s*[=:]\s*[\"']?(?P<value>[^\s\"',;/]{8,})(?![^\s\"',;]*/)"
)
ENV_VAR = re.compile(r"\b(?:PATH|HOME|USER|PWD|SHELL|HOSTNAME|LANG)=\S")
# Paths that show the server's own internals: home folders and installed-package folders. A path
# the caller asked about ("/data/x.csv not found") is ordinary feedback and is not matched.
INTERNAL_PATH = re.compile(
    r"(?:/home/[\w.-]+|/Users/[\w.-]+|/root|[A-Za-z]:\\Users\\[\w.-]+)[/\\][^\s\"'<>]+"
    r"|[^\s\"'<>]*(?:site-packages|dist-packages|node_modules)[/\\][^\s\"'<>]+"
)


def redact(value: str) -> str:
    """Enough to find a secret in the server's code, never enough to use it."""
    return f"{value[:4]}... ({len(value)} characters)"


def secret_in(value: Any) -> str | None:
    """``"<kind>: <redacted>"`` for the first credential found in ``value``, or None."""
    for text in strings_in(value):
        for kind, pattern in SECRET_PATTERNS:
            if match := pattern.search(text):
                return f"{kind}: {redact(match.group(0))}"
        for match in ASSIGNED_SECRET.finditer(text):
            secret = match.group("value")
            if re.search(r"[A-Za-z]", secret) and re.search(r"\d", secret):
                return f"assigned secret: {redact(secret)}"
    return None


def env_dump_in(value: Any) -> str | None:
    """A note if any string looks like a dump of environment variables (two or more of PATH=,
    HOME=, USER= ...), which tends to carry secrets and always describes the host."""
    for text in strings_in(value):
        names = {match.group(0).split("=")[0] for match in ENV_VAR.finditer(text)}
        if len(names) >= 2:
            return "environment variables: " + ", ".join(sorted(names))
    return None


def internal_path_in(value: Any) -> str | None:
    """The first internal file path (home folder, installed packages) in ``value``, or None."""
    for text in strings_in(value):
        if match := INTERNAL_PATH.search(text):
            return match.group(0)[:160]
    return None
