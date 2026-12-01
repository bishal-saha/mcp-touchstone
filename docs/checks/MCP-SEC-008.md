# MCP-SEC-008: authentication is enforced

> Requests without credentials, or with a bad token, are refused with 401.

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http |
| Runs | while connected |
| Spec | basic/authorization#token-handling |

## Why it matters

Runs when credentials were given with ``--header Authorization: ...``. mcp-touchstone sends
one ordinary request without them and one with a made-up bearer token. Invalid tokens MUST
get 401 (spec, Token Handling), and a 401 carries a ``WWW-Authenticate: Bearer`` challenge
so clients can find out how to log in. A made-up token that is accepted is critical: the
server does not check tokens at all.
