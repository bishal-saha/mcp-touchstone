# ADR 0004: Known-pattern security checks, and a judge only for weak signals

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Tool poisoning is text written to manipulate a model. Regular expressions catch the published
patterns cheaply and explainably, but they cannot tell a pushy-but-honest description from an
attack, and they produce false positives that make people switch a check off. A model can judge
the grey area, but its input is written by the attacker.

## Decision

- Signals are **strong** (invisible characters, hidden-instruction markers, hiding actions from
  the user, sending secret files to a destination) or **weak** (pushy wording, instructions about
  another tool, reading a secret file). Strong → high/critical; weak → low, "review it".
- An optional judge (`--judge`) decides **weak signals only**: poisoned → high, benign → dropped,
  undecided → stays low. It can never clear a strong signal. Default off; `mock` for tests;
  `claude` with escaped input, a fixed answer shape, no retries and a hard dollar cap.
- Every security check is documented as a known-pattern check: passing is not proof of safety.
- Attacks (`MCP-SEC-004`) run only against a sandboxed server.

## Consequences

- Clean-text tests are part of the specification: each false positive the review found became a
  test case.
- Novel attacks are missed until a pattern is added; the judge narrows, not closes, that gap.
