"""Run a stdio MCP server inside a locked-down Docker container (``--mode sandbox``).

The container has no network, a read-only root file system (only a small ``/tmp`` is writable),
no Linux capabilities, no privilege escalation, an unprivileged user and memory, CPU and process
limits. ``--init`` forwards signals so stdin EOF and SIGTERM behave as without Docker.

The current folder is mounted read-only at ``/work`` (``--sandbox-mount``). With no network,
``npx -y`` and ``uvx`` cannot download anything: the server must run offline from the mount or the
image (``--sandbox-image``).
"""

from __future__ import annotations

import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

import anyio

from mcp_touchstone.transport import TransportError
from mcp_touchstone.transport.stdio import StdioConnection

PYTHON_IMAGE = "python:3.12-slim"
UV_IMAGE = "ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
NODE_IMAGE = "node:24-bookworm-slim"
_IMAGES = {
    "python": PYTHON_IMAGE,
    "python3": PYTHON_IMAGE,
    "uv": UV_IMAGE,
    "uvx": UV_IMAGE,
    "node": NODE_IMAGE,
    "npx": NODE_IMAGE,
    "npm": NODE_IMAGE,
}


@dataclass(frozen=True)
class SandboxSpec:
    image: str | None = None  # None: chosen from the command
    mount: str | None = "."  # host folder mounted read-only at /work; None: no mount
    memory: str = "512m"
    cpus: str = "1"
    pids: int = 256
    docker: str = "docker"

    def describe(self, command: list[str]) -> str:
        mount = f"{Path(self.mount).resolve()} read-only at /work" if self.mount else "no mount"
        return (
            f"Docker {self.image or choose_image(command)}: no network, read-only root, "
            f"{self.memory} memory, {self.cpus} CPU, {mount}"
        )


def choose_image(command: list[str]) -> str:
    program = Path(command[0]).name if command else ""
    if program not in _IMAGES:
        raise ValueError(f"cannot choose a sandbox image for {program!r}; pass --sandbox-image")
    return _IMAGES[program]


def docker_command(command: list[str], spec: SandboxSpec, name: str) -> list[str]:
    image = spec.image or choose_image(command)
    args = [
        spec.docker, "run", "-i", "--rm", "--init", "--name", name,
        "--network", "none",
        "--read-only", "--tmpfs", "/tmp:rw,size=64m",  # noqa: S108 - a path inside the container
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "65534:65534",
        "--memory", spec.memory, "--cpus", spec.cpus, "--pids-limit", str(spec.pids),
        "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
    ]  # fmt: skip
    if spec.mount:
        args += ["-v", f"{Path(spec.mount).resolve()}:/work:ro", "-w", "/work"]
    return [*args, image, *command]


class SandboxedStdioConnection(StdioConnection):
    """A stdio connection to a server running in the sandbox; the container is always removed."""

    # Stopping goes through the Docker CLI and the container's teardown, which is slower than a
    # plain process; a short grace would report a server that exits correctly as one that needed
    # SIGTERM (MCP-TRAN-009).
    GRACE_SECONDS = 10.0

    def __init__(self, command: list[str], spec: SandboxSpec, **options: object) -> None:
        self.container = f"mcp-touchstone-{uuid.uuid4().hex[:12]}"
        self.spec = spec
        options.setdefault("grace_seconds", self.GRACE_SECONDS)
        super().__init__(docker_command(command, spec, self.container), **options)  # type: ignore[arg-type]

    async def start(self) -> None:
        if shutil.which(self.spec.docker) is None:
            raise TransportError("--mode sandbox needs Docker, which was not found")
        await super().start()

    async def aclose(self) -> None:
        await super().aclose()
        with anyio.CancelScope(shield=True), anyio.move_on_after(15):
            await anyio.run_process(
                [self.spec.docker, "rm", "-f", self.container],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
