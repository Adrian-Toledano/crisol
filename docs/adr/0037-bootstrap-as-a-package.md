# ADR-0037: `bootstrap` becomes a package of command groups

- Status: Accepted
- Date: 2026-12-20

## Context

`src/crisol/bootstrap.py` grew to about 1,000 lines, the most changed file of
the repository, and importing it cost about 350 ms of every command start-up
because every command loaded the builders of every group. The Phase 9 finding
bs-01 proposed one module per command group. The owner approved the split,
the plan change and the import-linter change, provided the behavior is the
same.

## Decision

`crisol.bootstrap` is a package. One module per group: `ports` (the port
choosers), `container`, `models`, `runtime`, `ui`, `doctor_sources`, `tune`,
`perf`. The package `__init__` is a lazy facade (a module `__getattr__`), so
`from crisol.bootstrap import X` still works and loads only the module of X.
Entrypoints import from the group module. Only `crisol.bootstrap.*` builds
adapters, and it still does not import entrypoints.

## Consequences

- A command loads only the wiring it needs; a change to one group touches a
  file of 20 to 440 lines.
- The import-linter ignore reads `crisol.bootstrap.** -> crisol.infrastructure.**`
  (the old single-module line stays, harmless).
- Tests that replace a name patch it where it is used, through
  `tests/unit/bootstrap_support.py`, so they do not depend on the layout.
- A new builder goes in the module of its command group, and into the facade
  map `HOME_OF_NAME`; a test fails if a listed name does not resolve.
