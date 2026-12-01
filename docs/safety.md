# Safety

mcp-touchstone is pointed at servers it does not trust, including other people's. It must never
be the reason a server lost data, and it must never be a way to attack the machine it runs on.

## What it calls

| Mode | Tools it may call | Transport |
|---|---|---|
| `safe` (default) | tools annotated `readOnlyHint: true`, plus `--allow-tool NAME` | stdio, HTTP |
| `--mode sandbox` | every tool | stdio only, inside Docker |
| `--i-own-this-server` | every tool | HTTP servers you own |

`readOnlyHint` is the server's own claim; the spec says clients must treat it as untrusted. Safe
mode sends read-only tools the fuzz catalogue (a minimal valid input, invalid inputs, a very long string, unusual characters), but a server that lies about a
destructive tool can still be harmed by it. **For a server you do not trust, use `--mode
sandbox`.** Every report lists each tool called and how many inputs it received.

## The sandbox

`--mode sandbox` runs a stdio server in a Docker container with: no network (`--network none`),
a read-only root with a small throw-away `/tmp`, all Linux capabilities dropped,
`no-new-privileges`, user `nobody`, memory, CPU and process limits, and `--init` for clean
signals. The current folder is mounted read-only at `/work` (`--sandbox-mount`, or `none`). Each
container is named and removed when the run ends; containers left by a killed run are removed by
the next one.

## Attack payloads

Only `MCP-SEC-004` sends attacks (path traversal, shell injection, server-side request forgery),
and only to a sandboxed server. Everything they touch is inside the container: a canary file with
a random token, marker files, a listener on the container's own loopback. Over HTTP the security
checks never attack: each probe is one ordinary read-only request with one header changed, or a
GET of the server's own OAuth metadata.

## Credentials and secrets

- `--header` values and `headers` in the config (which may only come from environment variables)
  are sent to the MCP endpoint only, never to a metadata URL, and never printed.
- Secrets found in a server's errors are reported as their kind, first four characters and length.

## The optional judge

`--judge claude` sends the text of borderline tool descriptions to the Claude API. It is off by
default, the report says how many characters were sent, a hard US-dollar cap is checked before
every call (no retries, worst-case estimate), and the judge can only decide weak signals: it can
never clear a strong one, so text written to fool it gains nothing.

## Running a scan of other people's servers

The ecosystem scan (`tools/ecosystem-scan`) installs each package inside a Docker image at build
time and runs it only in the sandbox; the package's code never runs on the host. Security findings
go to the maintainers privately first, with 90 days before any specific mention
([SECURITY.md](../SECURITY.md)).
