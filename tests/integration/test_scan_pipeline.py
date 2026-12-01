"""p7-s03: the whole scan pipeline on a two-server proving-ground "registry" (needs Docker)."""

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

ROOT = Path.cwd()


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")
def test_scan_on_the_proving_ground(tmp_path: Path) -> None:
    done = subprocess.run(
        [
            str(ROOT / "tools" / "ecosystem-scan"),
            "--servers",
            "tests/fixtures/scan/servers.toml",
            "--out",
            str(tmp_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert done.returncode == 0, done.stderr
    aggregate = (tmp_path / "aggregate.md").read_text()
    assert "| MCP-SEC-001 no hidden instructions in tool metadata | 1 of 2 |" in aggregate
    assert "pg-poisoned" not in aggregate and "pg-clean" not in aggregate
    assert sorted(p.name for p in (tmp_path / "disclosure").iterdir()) == ["pg-poisoned.md"]
