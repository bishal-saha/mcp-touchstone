# MCP-CONF-002: unknown protocol version is refused with -32022

> An unknown protocol version is refused with error -32022.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | basic/versioning#protocol-version-negotiation; schema UnsupportedVersion error |

## Why it matters

Every 2026-07-28 request names its protocol version. When a server does not support the version
asked for, it MUST answer ``-32022`` (UnsupportedProtocolVersion) and list the versions it does
support in ``data.supported``, so the client can retry with one of them. Over HTTP the status is
400. A server that quietly accepts any version will misread requests from future clients.
