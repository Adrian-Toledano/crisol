# ADR-0002: Clean Architecture, enforced by tooling

- Status: Accepted
- Date: 2026-12-08

## Context

The usual way this kind of project rots is coupling: business logic that imports an HTTP client,
a CLI that talks to the database directly. Discipline alone does not hold over months. The
original brief also proposed a top-level `loop/` layer and an `adapters/` folder next to
`infrastructure/`, which blurs the dependency rule (plan §0, P1 and P2).

## Decision

Four layers with one direction of dependency:

- `domain`: entities and ports. Standard library only.
- `application`: use cases and the loop engine. Depends on `domain` only.
- `infrastructure`: driven adapters (HTTP, subprocess, SQLite, Docker). Depends on `domain`.
- `entrypoints`: driving adapters (CLI, HTTP). Reaches infrastructure only through `bootstrap`.

`bootstrap` (a package since ADR-0037) is the only package that instantiates adapters. The rules are enforced by
`import-linter` contracts that run in `make check` and in CI, so a violation fails the build.

## Consequences

- The domain and application layers are testable without a GPU, a network or Docker, using the
  fakes in `infrastructure/fakes/`.
- Swapping an engine or storage backend means writing one adapter and changing `bootstrap`.
- Some code is more indirect than a script would be. That cost is accepted on purpose.
