# ADR 0002: A raw JSON-RPC layer, two spec profiles, the SDK as a test oracle

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

mcp-touchstone tests MCP servers, including broken ones. It must be able to send anything (wrong
ids, truncated frames, mismatched headers) and see exactly what comes back, including lines that
are not JSON at all. Official SDKs validate messages on the way in and out, which is right for
applications and wrong for a test tool: an SDK would hide or reject the very defects we look for.

The MCP specification also changed shape in revision 2026-07-28: the `initialize` handshake and
sessions are gone, every request carries its version and capabilities in `_meta`, and servers
must answer `server/discover`. Most servers in late 2026 still speak 2025-11-25.

## Decision

1. **Own JSON-RPC layer.** `jsonrpc.py` builds messages and classifies incoming ones without
   validating them; `transport/` (stdio, Streamable HTTP) correlates replies by id and records
   everything else (stdout noise, stray replies, server requests). No SDK at runtime.
2. **Two spec profiles, auto-detected.** *Modern* (2026-07-28) and *legacy* (2025-11-25 and
   earlier). Detection follows the spec's own backward-compatibility rules: probe with
   `server/discover`, fall back to `initialize` on any non-modern answer or a timeout, never fall
   back on a modern error. Every check declares the eras it applies to. A new spec revision is a
   new profile, not a rewrite.
3. **The official Python SDK is a test oracle only.** `mcp` is a dev dependency: integration tests
   run a real SDK server over stdio and HTTP, in both eras, to prove mcp-touchstone talks to real
   servers correctly. If the SDK and the spec disagree, mcp-touchstone follows the spec.

## Consequences

- Robustness and security checks can send malformed traffic through the same connection.
- More code to own: framing, SSE parsing, header encoding. Unit tests cover each.
- The era decision and its reasons (`Negotiation.evidence`) are shown in every report.
- SDK upgrades cannot silently change mcp-touchstone's behaviour, only its test results.
