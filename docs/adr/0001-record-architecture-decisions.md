# ADR-0001: Record architecture decisions

- Status: Accepted
- Date: 2026-12-08

## Context

Crisol is built over months by one person, with an AI assistant writing much of the code. The
reasons behind a choice are the first thing lost, and losing them is what leads to rewrites. A
previous attempt at this project rotted for exactly that reason.

## Decision

Every significant decision gets an ADR in `docs/adr/`, written from `0000-template.md` and
numbered in order. A superseded ADR is never deleted or rewritten: it stays, marked
`Superseded by ADR-XXXX`.

## Consequences

- A decision's rationale can be found without reading the git history.
- Writing the ADR is part of the Definition of Done for the phase that makes the decision.
- Minor choices (naming, formatting) do not need an ADR.
