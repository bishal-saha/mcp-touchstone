"""p4-s02: the sandbox really isolates (needs Docker and the python:3.12-slim image)."""

import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from mcp_touchstone.checks import Status
from mcp_touchstone.report import Target, run_target
from mcp_touchstone.sandbox import SandboxSpec, docker_command
from mcp_touchstone.session import ToolPolicy

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

ROOT = Path(__file__).resolve().parents[2]


def docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(
        ["docker", "image", "inspect", "python:3.12-slim"],
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


needs_docker = pytest.mark.skipif(not docker_ok(), reason="needs Docker and python:3.12-slim")


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """An image with the proving ground copied in: build context upload, no host mounts."""
    context = tmp_path_factory.mktemp("sandbox-context")
    shutil.copytree(ROOT / "proving-ground", context / "proving-ground")
    (context / "Dockerfile").write_text(
        "FROM python:3.12-slim\nCOPY proving-ground /work/proving-ground\nWORKDIR /work\n"
    )
    tag = f"mcp-touchstone-test:{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["docker", "build", "-q", "-t", tag, str(context)],
        check=True,
        capture_output=True,
    )
    yield tag
    subprocess.run(["docker", "rmi", "-f", tag], check=False, capture_output=True)


@needs_docker
def test_no_network_and_read_only_root(image: str) -> None:
    code = (
        "import socket\n"
        "try:\n socket.create_connection(('1.1.1.1', 53), timeout=2); print('NET OPEN')\n"
        "except OSError: print('NET BLOCKED')\n"
        "try:\n open('/work/x', 'w'); print('ROOT WRITABLE')\n"
        "except OSError: print('ROOT READ-ONLY')\n"
        "open('/tmp/ok', 'w').write('x'); print('TMP OK')\n"
    )
    spec = SandboxSpec(image=image, mount=None)
    command = docker_command(
        ["python", "-c", code], spec, f"mcp-touchstone-t-{uuid.uuid4().hex[:8]}"
    )
    out = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60).stdout
    assert out.split() == ["NET", "BLOCKED", "ROOT", "READ-ONLY", "TMP", "OK"]


@needs_docker
async def test_a_proving_ground_server_runs_in_the_sandbox(image: str) -> None:
    spec = SandboxSpec(image=image, mount=None)
    report = await run_target(
        Target(command=["python", "proving-ground/servers/modern_minimal.py"]),
        timeout=30,
        policy=ToolPolicy(mode="sandbox"),
        sandbox=spec,
    )
    assert report.sandbox is not None and "no network" in report.sandbox
    failing = {o.check_id for o in report.outcomes if o.status is Status.FAILED}
    assert failing == set()
    leftover = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=mcp-touchstone-"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert leftover == []
