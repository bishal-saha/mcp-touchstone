# MCP-ROB-001: survives malformed messages

> The server survives malformed messages and keeps answering.

| | |
|---|---|
| Suite | robustness |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | JSON-RPC 2.0 error handling; basic/index#messages |

## Why it matters

Clients have bugs, proxies cut messages short, and attackers send garbage on purpose. A
server must answer a malformed message with an error (or ignore it), never crash or stop
answering. mcp-touchstone sends eight broken messages (not JSON, truncated, wrong version,
bad id, numeric method, a batch, nothing to do, ``null``) and checks after each that the
server still answers a normal request. Over HTTP a 5xx answer to bad input, and over any
transport a stack trace in the answer, are reported too. No tool is called.
