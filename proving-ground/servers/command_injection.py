"""DEFECT (sandbox only): builds a shell command from its argument. Expected with
--mode sandbox: MCP-SEC-004 (critical)."""

import subprocess

from _kit import discover_result, guarded, modern, sandboxed_tool, serve

TOOL = sandboxed_tool("ping_host", "host", "Host name to check")


def ping(host: str) -> str:
    done = subprocess.run(  # noqa: S602 - the defect, on purpose
        f"echo checking {host}", shell=True, capture_output=True, text=True, timeout=5
    )
    return done.stdout


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "command-injection"),
        "tools/list": lambda params: modern({"tools": [TOOL]}),
        "tools/call": guarded(ping, "host"),
    }
)
