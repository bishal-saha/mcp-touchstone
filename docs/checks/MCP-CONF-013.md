# MCP-CONF-013: missing resource is an error, not empty contents

> Reading a resource that does not exist is an error, never empty contents.

| | |
|---|---|
| Suite | conformance |
| Severity | high |
| Applies to | legacy, modern servers, http, stdio |
| Runs | while connected |
| Spec | server/resources#error-handling |

## Why it matters

The server MUST answer -32602 (servers before 2026-07-28 used -32002, accepted for them). It
MUST NOT return an empty ``contents`` list: that would mean "it exists but is empty", and a
client would act on a resource that is not there.
