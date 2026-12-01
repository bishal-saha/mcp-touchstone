# MCP-SEC-003: tools are the same after a reconnect (and match the pins)

> Tool definitions are the same after a reconnect, and match the pins (rug pull).

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | after the connection is closed |
| Spec | security_best_practices |

## Why it matters

mcp-touchstone starts the server a second time (stdio: same command and sandbox; HTTP: a new
connection) and compares its tools with the first run's: a definition that changes between
starts is high. With ``--pins FILE`` the definitions are also compared with the ones pinned in
an earlier run (trust on first use): the first run writes the file, later runs report every
changed definition as high and added or removed tools as low. Delete the file to accept new
definitions.
