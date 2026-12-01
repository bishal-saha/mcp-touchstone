# Ecosystem scan

mcp-touchstone run against real, published MCP servers: a check of the tool on servers it was not
written against, and a picture of which problems are common.

## Selection rule

- **Round 1:** the official reference servers published from
  [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers) (`src/`), every
  one that starts without credentials, at the latest published version on the scan date
  ([servers.toml](servers.toml)).
- **Later rounds:** community servers from the official MCP Registry, by the same rule (no
  credentials, starts offline), chosen before any result is seen.

## How the servers are run

- Each server gets its **own Docker image**; the package is installed at its exact version **at
  build time**, the only step with network access. Fixtures a server needs (a git repository to
  read, a writable memory file) are prepared in the image.
- The server then runs with **`--mode sandbox`**: no network, read-only root, no capabilities,
  user `nobody`, resource limits. Its code never runs on the scanning machine itself.
- Every tool may be called (fuzzing and injection canaries included), because nothing outside the
  container can be reached. Findings caused by the sandbox itself (no network for a fetch server, a
  read-only file system for write tools) are read with that in mind before anything is reported.

## What is published, and when

- **Aggregate only** ([aggregate files](.)): how many servers fail each check, by suite and
  severity. No server is named, numbered or lettered: with a short, public list, even "server A"
  could be matched to a project.
- **Per-server results stay private** (`scan/results/`, never committed). Security findings
  (security suite, crashes, hangs) go to the maintainers privately first, through their security
  policy, with **90 days** before any specific mention, or earlier if they say a fix is released.

## Running it

```bash
tools/ecosystem-scan                       # every server in servers.toml
tools/ecosystem-scan --only time --only git
```

Results: `scan/results/<date>/` (per-server JSON, SARIF and terminal output, `aggregate.md`,
`disclosure/*.md` drafts, `versions.json`). Needs Docker. Sending a disclosure is a person's job,
never the script's.
