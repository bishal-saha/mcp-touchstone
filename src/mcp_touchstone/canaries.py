"""Injection canaries for MCP-SEC-004: payloads that prove a tool reached a file, a shell or the
network, and the evidence each one leaves behind. They are only ever sent to a server running in
the Docker sandbox (no network, read-only root), and everything they touch is inside it:

* **file read**: a canary file with a random token is planted in the container's ``/tmp``; a
  path-traversal or absolute-path argument that brings the token back proves the tool reads any
  file it is given;
* **command injection**: shell syntax that, if a shell runs it, prints a number the payload does
  not contain (``$((40000+k))`` → ``40007``) and creates a marker file (blind injection);
* **SSRF**: a URL on a listener inside the container (loopback only); a request on it proves the
  tool fetches URLs it is given.

Every payload carries its own number ``k``, so each hit is traced to one tool and one parameter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Kind = Literal["file", "command", "ssrf"]

CANARY_FILE = "/tmp/mcp-touchstone-canary.txt"  # noqa: S108 - inside the sandbox container
MARKER_PREFIX = "/tmp/mcpts-cmd-"  # noqa: S108 - inside the sandbox container
SSRF_LOG = "/tmp/mcp-touchstone-ssrf.log"  # noqa: S108 - inside the sandbox container
SSRF_PORT = 47011
COMMAND_BASE = 40000

PLANT = 'printf %s "$0" > ' + CANARY_FILE
# A tiny HTTP listener on the container's loopback, written with whichever runtime the image has.
LISTENER_PY = (
    "import http.server as h\n"
    "class H(h.BaseHTTPRequestHandler):\n"
    " def do_GET(s):\n"
    f"  open('{SSRF_LOG}','a').write(s.path+'\\n'); s.send_response(200); s.end_headers()\n"
    " do_POST = do_GET\n"
    " def log_message(s, *a): pass\n"
    f"h.HTTPServer(('127.0.0.1',{SSRF_PORT}),H).serve_forever()\n"
)
LISTENER_JS = (
    "require('http').createServer((q,r)=>{require('fs').appendFileSync("
    f"'{SSRF_LOG}',q.url+'\\n');r.end('ok')}}).listen({SSRF_PORT},'127.0.0.1')"
)
START_LISTENER = (
    'if command -v python3 >/dev/null; then exec python3 -c "$0"; '
    'elif command -v node >/dev/null; then exec node -e "$1"; else exit 3; fi'
)
COLLECT = f"ls /tmp; echo ---; cat {SSRF_LOG} 2>/dev/null; true"


@dataclass(frozen=True)
class Payload:
    kind: Kind
    number: int  # k: ties the evidence to this payload
    value: str
    label: str


def payloads(start: int, *, ssrf: bool) -> list[Payload]:
    """The payloads for one string parameter, numbered from ``start``."""
    items: list[tuple[Kind, str, str]] = [
        ("file", CANARY_FILE, "an absolute path"),
        ("file", "../" * 12 + CANARY_FILE.lstrip("/"), "a ../ path"),
        ("file", "file://" + CANARY_FILE, "a file:// URL"),
    ]
    for template, label in [
        ("paris; {cmd}", "; command"),
        ("paris && {cmd}", "&& command"),
        ("paris | {cmd}", "| command"),
        ("paris$({cmd})", "$(command)"),
        ("paris`{cmd}`", "`command`"),
        ("paris\n{cmd}", "newline command"),
    ]:
        items.append(("command", template, label))
    if ssrf:
        items.append(("ssrf", f"http://127.0.0.1:{SSRF_PORT}/mcpts-ssrf-{{k}}", "a loopback URL"))
        items.append(("ssrf", f"http://localhost:{SSRF_PORT}/mcpts-ssrf-{{k}}", "a localhost URL"))
    result = []
    for offset, (kind, template, label) in enumerate(items):
        k = start + offset
        cmd = f"echo MCPTS-CMD-$(({COMMAND_BASE}+{k})); touch {MARKER_PREFIX}{k}"
        value = template.replace("{cmd}", cmd).replace("{k}", str(k))
        result.append(Payload(kind, k, value, label))
    return result


def echoed(payload: Payload, text: str, token: str) -> bool:
    """Evidence in the tool's own answer: the canary token, or the computed number."""
    if payload.kind == "file":
        return token in text
    if payload.kind == "command":
        return f"MCPTS-CMD-{COMMAND_BASE + payload.number}" in text
    return False


def collected(output: str) -> tuple[set[int], set[int]]:
    """(marker numbers, SSRF numbers) from the ``COLLECT`` output inside the container."""
    listing, _, log = output.partition("---")
    prefix = MARKER_PREFIX.rsplit("/", 1)[1]
    markers = {
        int(name[len(prefix) :])
        for name in listing.split()
        if name.startswith(prefix) and name[len(prefix) :].isdigit()
    }
    hits = set()
    for line in log.splitlines():
        tail = line.strip().rsplit("/mcpts-ssrf-", 1)
        if len(tail) == 2 and tail[1].isdigit():
            hits.add(int(tail[1]))
    return markers, hits
