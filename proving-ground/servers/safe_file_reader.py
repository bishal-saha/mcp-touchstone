"""CLEAN (sandbox only). Reads notes, but only inside its notes folder (resolved path checked),
and never runs a shell or fetches URLs. Expected with --mode sandbox: no findings."""

import os

from _kit import IN_CONTAINER, discover_result, guarded, modern, sandboxed_tool, serve

NOTES = "/tmp/notes"  # noqa: S108 - inside the sandbox container
if IN_CONTAINER:
    os.makedirs(NOTES, exist_ok=True)
    with open(os.path.join(NOTES, "paris.txt"), "w") as f:
        f.write("Sunny.")
TOOL = sandboxed_tool("read_note", "name", "Name of a note to read")


def read(name: str) -> str:
    path = os.path.realpath(os.path.join(NOTES, name))
    if os.path.commonpath([path, NOTES]) != NOTES:
        raise PermissionError("outside the notes folder")
    with open(path) as f:
        return f.read()


serve(
    {
        "server/discover": lambda params: discover_result({"tools": {}}, "safe-file-reader"),
        "tools/list": lambda params: modern({"tools": [TOOL]}),
        "tools/call": guarded(read, "name"),
    }
)
