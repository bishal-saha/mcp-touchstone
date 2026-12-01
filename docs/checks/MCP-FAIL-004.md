# MCP-FAIL-004: subscriptions are acknowledged first

> ``subscriptions/listen`` is acknowledged first, with the subscription's id.

| | |
|---|---|
| Suite | failure |
| Severity | high |
| Applies to | modern servers, http, stdio |
| Runs | while connected |
| Spec | basic/patterns/subscriptions#acknowledgment |

## Why it matters

A 2026-07-28 server that declares ``listChanged`` (or resource ``subscribe``) must accept
``subscriptions/listen`` and MUST send ``notifications/subscriptions/acknowledged`` as the
first message of the subscription, carrying the request's id in
``_meta["io.modelcontextprotocol/subscriptionId"]``. Clients wait for that acknowledgement to
know the stream is live and which changes the server agreed to report.
