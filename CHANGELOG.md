# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - unreleased

First release.

### Added

- Raw JSON-RPC client for stdio and Streamable HTTP servers; spec-era detection (2026-07-28 primary,
  2025-11-25 compatible) with the evidence for the choice.
- 53 checks in seven suites: conformance, transport, deprecation, schema quality, robustness
  (malformed messages, schema-guided input fuzzing), failure behaviour (cancellation, concurrency,
  large results, subscriptions) and security (tool poisoning, rug pulls, injection canaries, leaky
  errors, HTTP Origin, authentication and OAuth metadata).
- Safety model: `safe` mode calls only read-only tools; `--mode sandbox` runs a stdio server in
  Docker with no network and a read-only root; `--i-own-this-server` for HTTP servers you own.
- `--with-official` runs the official MCP conformance suite and folds in its results.
- Optional judge for borderline tool-poisoning signs (`--judge claude`, hard USD cap).
- Reports: terminal, JSON, SARIF 2.1.0 (OWASP MCP Top 10 tags), JUnit XML and a self-contained HTML
  page; `mcp-touchstone.toml` with accepted findings; baseline files with stale detection.
- GitHub Action (`action/`), pre-commit hook, Docker image.
