# ADR 0003: A named, deterministic fuzz catalogue instead of random inputs

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The design planned Hypothesis to generate tool inputs from each `inputSchema`. Random inputs find
surprising bugs, but a finding is only useful if it can be reproduced from the report, and the
proving ground must expect exact results. Many servers also coerce input on purpose (`"5"` → `5`),
so "a wrong type was accepted" is not always a defect.

## Decision

`fuzz.py` builds a fixed, ordered catalogue per tool, every case named ("missing required
'city'", "100,000-character string for 'city'"). A case is held against the server (`judged`)
only when the schema really forbids it (checked with `jsonschema`) **and** no coercion could rescue
it. A hard budget (`--fuzz-budget`) caps calls; the most useful cases come first.

## Consequences

- Every finding is reproducible from its name; the proving ground is exact.
- Unusual bugs outside the catalogue are missed; random generation stays on the backlog as an
  opt-in mode.
