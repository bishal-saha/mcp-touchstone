"""CLEAN. A correct 2025-11-25 server (initialize handshake, no server/discover).

Expected: detected as legacy, no findings.
"""

from _kit import LEGACY, TOOLS, serve

serve(
    {
        "initialize": lambda params: {
            "protocolVersion": LEGACY,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "legacy-minimal", "version": "1.0.0"},
        },
        "ping": lambda params: {},
        "tools/list": lambda params: {"tools": TOOLS},
    },
    check_modern=False,
)
