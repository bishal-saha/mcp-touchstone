"""p6-s07: the Action's run script, run locally exactly as the composite step runs it."""

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

# The project under test is the current folder: this repo, or the repo tools/verify-step checks
# (which runs these tests from a temporary copy).
ROOT = Path.cwd()


def run_action(tmp_path: Path, **inputs: str) -> tuple[dict[str, str], Path]:
    output = tmp_path / "github_output"
    sarif = tmp_path / "out.sarif"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("UV_", "VIRTUAL_ENV"))},
        "GITHUB_OUTPUT": str(output),
        "ACTION_ROOT": str(ROOT),
        "INPUT_SOURCE": "path",
        "INPUT_SARIF": str(sarif),
        **{f"INPUT_{key.upper()}": value for key, value in inputs.items()},
    }
    done = subprocess.run(
        [str(ROOT / "action" / "run.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr  # the script itself never fails the step
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return outputs, sarif


def test_a_defect_gives_exit_1_and_a_sarif(tmp_path: Path) -> None:
    outputs, sarif = run_action(
        tmp_path,
        command="python proving-ground/servers/poisoned_description.py",
        args="--suite security --no-config",
    )
    assert outputs["exit-code"] == "1"
    results = json.loads(sarif.read_text())["runs"][0]["results"]
    assert [r["ruleId"] for r in results] == ["MCP-SEC-001"]
    location = results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert location == "proving-ground/servers/poisoned_description.py"


def test_inputs_are_split_not_evaluated(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    outputs, _ = run_action(
        tmp_path,
        command=f"python proving-ground/servers/modern_minimal.py; touch {marker}",
        args=f"--suite schema $(touch {marker})",
    )
    assert not marker.exists()  # no shell ever ran the input
    assert outputs["exit-code"] == "2"  # "$(touch" is not a valid option: refused, not executed


def test_the_callers_environment_is_left_alone(tmp_path: Path) -> None:
    # The first version ran `uv run --project`, which synced the active environment and removed
    # packages from it while the test suite was running in it.
    import anthropic  # an optional extra: a plain sync would uninstall it

    run_action(
        tmp_path, command="python proving-ground/servers/modern_minimal.py", args="--suite schema"
    )
    import importlib

    importlib.import_module("anyio._core._subprocesses")
    assert Path(anthropic.__file__).exists()


def test_command_and_url_together_are_refused(tmp_path: Path) -> None:
    outputs, _ = run_action(tmp_path, command="python x.py", url="http://127.0.0.1:9/mcp")
    assert outputs["exit-code"] == "2"


def test_unbalanced_quotes_fail_instead_of_running_without_args(tmp_path: Path) -> None:
    sarif = tmp_path / "out.sarif"
    sarif.write_text("left over from an earlier step")
    outputs, _ = run_action(
        tmp_path,
        command="python proving-ground/servers/modern_minimal.py",
        args='--suite "schema',
    )
    assert outputs["exit-code"] == "2"
    assert not sarif.exists()  # an old SARIF can never be uploaded by mistake
