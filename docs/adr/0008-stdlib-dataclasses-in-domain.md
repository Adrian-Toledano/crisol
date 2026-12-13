# ADR-0008: Stdlib dataclasses in the domain

- Status: Accepted
- Date: 2026-12-13

## Context

The domain must stay free of third-party libraries so it can be reasoned
about and tested alone (ADR-0002). Validation libraries such as Pydantic
belong where untrusted data enters.

## Decision

Domain entities are `dataclasses(frozen=True, slots=True)` from the standard
library, and ports are `Protocol` classes. Pydantic is used only at the
edges: the settings (`config`) and, later, HTTP schemas.

## Consequences

- Entities validate themselves in `__post_init__` where they need to.
- Parsing and validation of external input happens in `config` and in the
  adapters, which convert it into domain objects.
- import-linter keeps third-party imports out of `domain`.
