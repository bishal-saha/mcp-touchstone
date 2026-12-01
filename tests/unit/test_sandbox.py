"""p4-s02: the sandbox's docker command and image choice (no Docker needed)."""

import os
from pathlib import Path

import pytest

from mcp_touchstone.sandbox import (
    NODE_IMAGE,
    PYTHON_IMAGE,
    UV_IMAGE,
    SandboxSpec,
    choose_image,
    docker_command,
)


@pytest.mark.parametrize(
    ("program", "image"),
    [
        ("python", PYTHON_IMAGE),
        ("/usr/bin/python3", PYTHON_IMAGE),
        ("uvx", UV_IMAGE),
        ("npx", NODE_IMAGE),
        ("node", NODE_IMAGE),
    ],
)
def test_image_from_command(program: str, image: str) -> None:
    assert choose_image([program, "x"]) == image


def test_unknown_program_needs_an_image() -> None:
    with pytest.raises(ValueError, match="--sandbox-image"):
        choose_image(["./my-server"])


def test_docker_command_locks_everything_down(tmp_path: Path) -> None:
    command = docker_command(["python", "server.py"], SandboxSpec(mount=str(tmp_path)), "box1")
    joined = " ".join(command)
    for flag in [
        "run -i --rm --init --name box1",
        "--network none",
        "--read-only",
        "--cap-drop ALL",
        "--security-opt no-new-privileges",
        "--user 65534:65534",
        "--memory 512m --memory-swap 512m",
        "--cpus 1",
        "--pids-limit 256",
        f"--label mcp-touchstone.pid={os.getpid()}",
        f"--mount type=bind,source={tmp_path.resolve()},target=/work,readonly -w /work",
    ]:
        assert flag in joined, flag
    assert command[-3:] == [PYTHON_IMAGE, "python", "server.py"]


def test_no_mount_and_explicit_image() -> None:
    command = docker_command(["./srv"], SandboxSpec(image="my/img:1", mount=None), "box2")
    assert "--mount" not in command
    assert command[-2:] == ["my/img:1", "./srv"]
