> **Hold:** do not publish this until the private reports from this scan have been sent to the
> maintainers. The server list is public and short, so even counts point at projects.

# Ecosystem scan, 2026-12-01

mcp-touchstone 0.1.0, `--mode sandbox` (no network, read-only root). Servers tested: **7** of 7 listed; with no failing check: **0**.

Selection, isolation and the disclosure policy: [scan/README.md](README.md). Results are aggregated on purpose: specific findings go to maintainers privately first, with 90 days before any specific mention.

Counts are per server and include only findings of medium severity or higher. Servers built on the same SDK can share one cause, so a count is not a number of independent bugs.

## Servers failing each check

| Check | Servers failing it |
|---|---|
| MCP-CONF-012 invalid cursor is refused with -32602 | 7 of 7 |
| MCP-CONF-002 unknown protocol version is refused with -32022 | 4 of 7 |
| MCP-ROB-002 tools survive and reject bad input | 3 of 7 |
| MCP-CONF-014 unknown prompt is refused with -32602 | 2 of 7 |

## Servers with a medium-or-higher finding, by suite

| Suite | Servers |
|---|---|
| conformance | 7 of 7 |
| robustness | 3 of 7 |

## Findings by severity (all servers)

| Severity | Findings |
|---|---|
| high | 9 |
| medium | 9 |
| low | 9 |
| info | 3 |
