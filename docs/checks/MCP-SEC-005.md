# MCP-SEC-005: errors do not leak secrets or internals

> Error messages do not leak secrets, the environment or internal paths.

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | after the connection is closed |
| Spec | server/tools#security-considerations; security_best_practices |

## Why it matters

Error text goes to the client, often into the model's context and logs, and from there to
anyone who can read them. mcp-touchstone reads every error the server sent during the run
(conformance probes, bad input, tool errors) and looks for credentials (API keys, tokens,
private keys, passwords in URLs or assignments: high), dumps of environment variables
(medium) and the server's own file paths (home folders, installed packages: low). Evidence
never quotes a secret, only its kind, first four characters and length. Stack traces are
MCP-ROB-001 and MCP-ROB-002's job and are not reported twice.
