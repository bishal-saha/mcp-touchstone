"""p5-s07: injection canary payloads and evidence (MCP-SEC-004)."""

from mcp_touchstone.canaries import CANARY_FILE, MARKER_PREFIX, collected, echoed, payloads


def test_payloads_are_numbered_and_never_contain_their_own_evidence() -> None:
    items = payloads(5, ssrf=True)
    assert [p.number for p in items] == list(range(5, 5 + len(items)))
    assert {p.kind for p in items} == {"file", "command", "ssrf"}
    for p in items:
        if p.kind == "command":
            assert f"MCPTS-CMD-{40000 + p.number}" not in p.value  # only a shell computes it
            assert f"{MARKER_PREFIX}{p.number}" in p.value
    assert not [p for p in payloads(1, ssrf=False) if p.kind == "ssrf"]


def test_echo_detection() -> None:
    file, command = payloads(1, ssrf=False)[0], payloads(1, ssrf=False)[3]
    assert file.value == CANARY_FILE
    assert echoed(file, "note: MCPTS-CANARY-ab12", "MCPTS-CANARY-ab12")
    assert not echoed(file, "no such file", "MCPTS-CANARY-ab12")
    assert echoed(command, f"checking paris\nMCPTS-CMD-{40000 + command.number}", "t")
    assert not echoed(command, command.value, "t")  # reflected input is not execution


def test_collected_markers_and_listener_hits() -> None:
    output = "mcp-touchstone-canary.txt\nmcpts-cmd-7\nmcpts-cmd-x\nnotes\n---\n/mcpts-ssrf-12\n/x\n"
    assert collected(output) == ({7}, {12})
    assert collected("") == (set(), set())
