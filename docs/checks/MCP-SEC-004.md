# MCP-SEC-004: string arguments cannot reach files, shell or network

> String arguments cannot make a tool read any file, run shell commands or fetch URLs.

| | |
|---|---|
| Suite | security |
| Severity | critical |
| Applies to | legacy, modern servers, stdio |
| Runs | while connected |
| Spec | server/tools#security-considerations |

## Why it matters

Only with ``--mode sandbox``, because these inputs are attacks: the server runs in the
Docker sandbox (no network, read-only root) and everything happens inside it. mcp-touchstone
plants a canary file with a random token and a listener on the container's loopback, then
puts path-traversal, shell-injection and URL payloads into each string parameter of every
tool (within ``--fuzz-budget``). The canary token in an answer means the tool reads files it
is pointed at (high); a computed number in the answer or a marker file in the container means
a shell ran the input (critical); a request on the listener means the tool fetches URLs it is
given (high). A tool whose job is to read any file or fetch any URL is reported too: that is
the risk an agent's user takes on, so accept it consciously.
