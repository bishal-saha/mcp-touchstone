# MCP-SEC-009: OAuth protected-resource metadata is discoverable and coherent

> OAuth Protected Resource Metadata can be found and makes sense.

| | |
|---|---|
| Suite | security |
| Severity | high |
| Applies to | legacy, modern servers, http |
| Runs | while connected |
| Spec | basic/authorization/authorization-server-discovery; RFC 9728 |

## Why it matters

Runs when a request without credentials gets 401 with a ``Bearer`` challenge (API keys and
Basic auth are skipped: MCP authorization is optional). Clients find the authorization server
through Protected Resource Metadata (RFC 9728): the ``resource_metadata`` URL in the
``WWW-Authenticate`` challenge, or the well-known URI. Servers MUST offer one of them, and
the document MUST list at least one ``authorization_servers`` entry (high when missing). Its
``resource`` should identify this server: clients reject a mismatch, so login fails
(medium). Off this machine, every URL in it must be https (high). Only the server's own
origin is fetched, without the credentials.
