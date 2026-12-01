"""p7-s03: the ecosystem scan's testable parts (no Docker)."""

import datetime as dt
from pathlib import Path

import pytest

from mcp_touchstone.scan import (
    Server,
    ServerOutcome,
    aggregate,
    disclosure_draft,
    dockerfile,
    load_servers,
)

ROOT = Path(__file__).resolve().parents[2]


def server(**fields: object) -> Server:
    base = dict(
        id="time",
        ecosystem="pypi",
        package="mcp-server-time",
        version="1.0",
        command=["mcp-server-time"],
    )
    return Server(**{**base, **fields})  # type: ignore[arg-type]


def report(*outcomes: dict) -> dict:
    return {"outcomes": list(outcomes)}


def failed(check: str, suite: str, severity: str) -> dict:
    return {
        "id": check,
        "title": f"title of {check}",
        "suite": suite,
        "status": "failed",
        "findings": [{"severity": severity, "message": f"{check} message", "evidence": "ev"}],
    }


def test_the_real_server_list_loads_and_pins_versions() -> None:
    servers = load_servers(ROOT / "scan" / "servers.toml")
    assert {s.id for s in servers} == {
        "everything",
        "filesystem",
        "memory",
        "sequential-thinking",
        "fetch",
        "git",
        "time",
    }
    assert all(s.version and s.version[0].isdigit() for s in servers)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ('id = "Bad Id"', "id must be"),
        ('version = "1.0; curl evil"', "plain names"),
        ('ecosystem = "cargo"', "ecosystem must be"),
        ("command = []", "command must be"),
        ('version = "latest"', "plain names"),
        ('version = "2"', "plain names"),
        ('env = { A = "x\\nRUN curl evil" }', "no line breaks"),
    ],
)
def test_values_that_reach_a_dockerfile_are_checked(tmp_path: Path, text: str, error: str) -> None:
    fields = {
        "id": '"time"',
        "ecosystem": '"pypi"',
        "package": '"mcp-server-time"',
        "version": '"1.0"',
        "command": '["mcp-server-time"]',
    }
    key = text.split(" = ")[0]
    fields[key] = text.split(" = ", 1)[1]
    path = tmp_path / "s.toml"
    path.write_text("[[server]]\n" + "\n".join(f"{k} = {v}" for k, v in fields.items()))
    with pytest.raises(ValueError, match=error):
        load_servers(path)


def test_dockerfiles() -> None:
    npm = dockerfile(
        server(ecosystem="npm", package="@scope/server-x", version="2.0.0", env={"A": "/srv/a"})
    )
    assert (
        "FROM node:" in npm and "npm install -g --no-fund --no-audit @scope/server-x@2.0.0" in npm
    )
    assert "ENV A=/srv/a" in npm
    pypi = dockerfile(server(apt=["git"], setup=["git init /srv/repo"]))
    assert "apt-get install -y --no-install-recommends git" in pypi
    assert (
        "pip install --no-cache-dir mcp-server-time==1.0" in pypi
        and "RUN git init /srv/repo" in pypi
    )


def test_aggregate_names_no_server() -> None:
    outcomes = [
        ServerOutcome(
            server(id="alpha-server"), report(failed("MCP-SEC-001", "security", "high")), 1
        ),
        ServerOutcome(
            server(id="beta-server"), report(failed("MCP-SEC-001", "security", "low")), 1
        ),
        ServerOutcome(server(id="gamma-server"), report(), 0),
        ServerOutcome(server(id="delta-server"), None, 2, "could not start"),
    ]
    text = aggregate(outcomes, version="0.1.0", date="2026-12-01")
    assert "| MCP-SEC-001 title of MCP-SEC-001 | 1 of 3 |" in text  # the low one does not count
    assert "same SDK can share one cause" in text
    assert "Servers tested: **3** of 4 listed; with no failing check: **1**" in text
    for name in ("alpha", "beta", "gamma", "delta", "mcp-server-time", "server A"):
        assert name not in text


def test_disclosure_only_for_security_or_breakage() -> None:
    today = dt.date(2026, 12, 1)
    low_schema = ServerOutcome(server(), report(failed("MCP-SCHM-008", "schema", "medium")), 1)
    assert disclosure_draft(low_schema, version="0.1.0", today=today) is None
    crash = ServerOutcome(
        server(maintainer="https://x/security"),
        report(failed("MCP-ROB-002", "robustness", "high")),
        1,
    )
    draft = disclosure_draft(crash, version="0.1.0", today=today)
    assert draft is not None and draft.startswith("# DRAFT (not sent)")
    assert "2027-03-01" in draft and "To: https://x/security" in draft


def test_local_packages_stay_inside_the_repository(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[[server]]\nid = "x"\necosystem = "local"\npackage = "/home/someone"\n'
        'version = "0.0.0"\ncommand = ["python", "x.py"]\n'
    )
    with pytest.raises(ValueError, match="inside the repository"):
        load_servers(path)


def test_disclosure_repro_builds_the_image() -> None:
    crash = ServerOutcome(server(), report(failed("MCP-ROB-002", "robustness", "high")), 1)
    draft = disclosure_draft(crash, version="0.1.0", today=dt.date(2026, 12, 1))
    assert draft is not None
    assert "pip install --no-cache-dir mcp-server-time==1.0" in draft
    assert "--sandbox-image scan-time --sandbox-mount none -- mcp-server-time" in draft
