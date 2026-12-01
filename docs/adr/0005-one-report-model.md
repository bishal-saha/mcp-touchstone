# ADR 0005: One report model; SARIF locations and fingerprints

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Results go to people (terminal, HTML), to CI (JUnit, exit codes) and to code scanning (SARIF).
GitHub shows a SARIF result only with a file location and merges results it cannot tell apart, but
an MCP server's problems are about behaviour, not lines of code. Teams also need to accept known
findings without hiding them.

## Decision

- One `Report` model; each format is a pure function of it (`report/writers.py`).
- A finding's **fingerprint** is sha256 of its check id and its message with numbers normalised,
  except inside quoted names. It drives the baseline and SARIF's `primaryLocationLineHash`.
- SARIF results point at the server's entry file (or `--sarif-location`), line 1. No
  `automationDetails`, so the upload's `category` keeps servers apart.
- Accepted findings (config `[[ignore]]` with a reason, or baseline) stay in every format, marked;
  SARIF `suppressions` make GitHub show them dismissed.

## Consequences

- A new format is one file. All alerts for a server sit on one file and line, distinguished by
  rule and fingerprint.
- Rewording a check's message changes fingerprints: baselines must be rewritten after such a
  change (noted in the changelog when it happens).
