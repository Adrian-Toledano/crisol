# ADR-0036: Performance measurement, a command for the product and a script for the tools

- Status: Accepted
- Date: 2026-12-20

## Context

Phase 10 needs numbers on where time and memory go: the CLI commands, the load,
unload and swap of a model through the real stack, the memory of the CLI and
the GPU, the per-function time of Crisol's own code, and the time of the
developer's tools (`make check`, `make mutate`, the slowest tests, CI). The
machine is the owner's personal PC, so runs are short, say how long they take
and ask first. Alternatives: everything as scripts (simple, but the runtime
probes would duplicate the wiring of `bootstrap` (a package since ADR-0037) and stay untested), or
everything in the CLI (it would put `make` and `gh` calls in the shipped
package).

## Decision

Two entry points that write the same `perf.csv`. `crisol perf` (run, report,
compare, profile) times the product and reuses the existing ports; no new port.
`scripts/perf_tooling.py` and `scripts/mutate_progress.py` time the developer's
tools. The per-function profile uses the standard library `cProfile` (no new
dependency) and writes `profile.csv`. The CSV follows the Phase 6 convention:
the header is the schema, append only, read by column name. The baseline is
kept in `docs/perf-baseline.md`; a change counts only when the ranges of two
commits do not overlap.

## Consequences

The product can time its own stack; the tools stay out of the package. The
profile ranks functions but its seconds are inflated by the profiler (the
overhead is measured and printed). Two writers share one file, so the header
upgrade rule must be tested. Nothing is optimized in this phase: it ends with a
baseline and a ranked list of bottlenecks.

`CommandRunner`, `StateGuard` and `OutputRunner` are internal injection seams
so tests can replace the subprocess, the file restore and the output reader.
They are not ports: they are not in `domain/ports.py`, so they have no
contract test.
