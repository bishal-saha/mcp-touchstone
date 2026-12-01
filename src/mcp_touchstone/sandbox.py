"""Run a stdio MCP server inside a locked-down Docker container (``--mode sandbox``).

The container has no network, a read-only root file system (only a small ``/tmp`` is writable),
no Linux capabilities, no privilege escalation, an unprivileged user and memory, CPU and process
limits. ``--init`` forwards signals so stdin EOF and SIGTERM behave as without Docker.

The current folder is mounted read-only at ``/work`` (``--sandbox-mount``). With no network,
``npx -y`` and ``uvx`` cannot download anything: the server must run offline from the mount or the
image (``--sandbox-image``).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

import anyio

from mcp_touchstone.transport import TransportError
from mcp_touchstone.transport.stdio import StdioConnection

LABEL = "mcp-touchstone.pid"  # the pid of the mcp-touchstone run that owns the container
PULL_TIMEOUT = 600.0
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
        "--memory", spec.memory, "--memory-swap", spec.memory,
        "--cpus", spec.cpus, "--pids-limit", str(spec.pids),
        "--label", f"{LABEL}={os.getpid()}",
        "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
    ]  # fmt: skip
    if spec.mount:
        # --mount (unlike -v) fails if the folder does not exist instead of creating it as root.
        source = Path(spec.mount).resolve()
        args += ["--mount", f"type=bind,source={source},target=/work,readonly", "-w", "/work"]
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
        self._server_command = list(command)
        options.setdefault("grace_seconds", self.GRACE_SECONDS)
        super().__init__(docker_command(command, spec, self.container), **options)  # type: ignore[arg-type]

    async def start(self) -> None:
        if shutil.which(self.spec.docker) is None:
            raise TransportError("--mode sandbox needs Docker, which was not found")
        await self._remove_orphans()
        await self._ensure_image()
        await super().start()

    async def _docker(self, *args: str, timeout: float = 30.0) -> tuple[int, str]:
        with anyio.fail_after(timeout):
            done = await anyio.run_process(
                [self.spec.docker, *args], check=False, stderr=subprocess.STDOUT
            )
        return done.returncode, done.stdout.decode(errors="replace")

    async def run_inside(self, script: str, *args: str, detach: bool = False) -> tuple[int, str]:
        """Run ``sh -c script`` inside the running container, as its unprivileged user (the
        canary checks plant files and a loopback listener there). ``args`` become $0, $1 ..."""
        flags = ["-d"] if detach else []
        try:
            return await self._docker("exec", *flags, self.container, "sh", "-c", script, *args)
        except TimeoutError:
            return 124, "docker exec timed out"

    async def _ensure_image(self) -> None:
        """Pull the image first, so a slow first download is not mistaken for a dead server."""
        image = self.spec.image or choose_image(self._server_command)
        code, _ = await self._docker("image", "inspect", image)
        if code != 0:
            try:
                code, out = await self._docker("pull", image, timeout=PULL_TIMEOUT)
            except TimeoutError:
                raise TransportError(
                    f"pulling {image} took longer than {PULL_TIMEOUT:g} s"
                ) from None
            if code != 0:
                raise TransportError(f"could not pull {image}: {out.strip()[-200:]}")

    async def _remove_orphans(self) -> None:
        """Remove sandbox containers left by runs that were killed before they could clean up."""
        code, out = await self._docker(
            "ps",
            "-a",
            "--filter",
            f"label={LABEL}",
            "--format",
            f'{{{{.ID}}}} {{{{.Label "{LABEL}"}}}}',
        )
        if code != 0:
            return
        for line in out.splitlines():
            container, _, pid = line.partition(" ")
            if pid.isdigit() and not _alive(int(pid)):
                await self._docker("rm", "-f", container)

    async def aclose(self) -> None:
        await super().aclose()
        with anyio.CancelScope(shield=True), anyio.move_on_after(15):
            await anyio.run_process(
                [self.spec.docker, "rm", "-f", self.container],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    return True
