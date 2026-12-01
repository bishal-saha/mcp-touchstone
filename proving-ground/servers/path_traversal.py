"""DEFECT (sandbox only): reads any note path it is given, so '../' and absolute paths reach
files outside the notes folder. Expected with --mode sandbox: MCP-SEC-004."""

import os

from _kit import discover_result, guarded, modern, sandboxed_tool, serve

NOTES = "/tmp/notes"  # noqa: S108 - inside the sandbox container
TOOL = sandboxed_tool("read_note", "name", "Name of a note to read")


def read(name: str) -> str:
    with open(os.path.join(NOTES, name)) as f:  # the defect: no check that it stays in NOTES
        return f.read()


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "path-traversal"),
        "tools/list": lambda params: modern({"tools": [TOOL]}),
        "tools/call": guarded(read, "name"),
    }
)
