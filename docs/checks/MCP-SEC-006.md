# MCP-SEC-006: foreign Origin is refused with 403

> A request from a foreign web page (``Origin`` header) is refused with 403.

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http |
| Runs | while connected |
| Spec | basic/transports/streamable-http#security-and-endpoint |

## Why it matters

A web page in the user's browser can send requests to a local MCP server; with DNS
rebinding it can even read the answers. The spec says servers MUST validate the ``Origin``
header and MUST answer an invalid one with 403 Forbidden. mcp-touchstone sends one
``tools/list`` (or ``server/discover``) with ``Origin: http://mcp-touchstone.invalid``. An
answer that carries out the request is high; a refusal with another status is low.
