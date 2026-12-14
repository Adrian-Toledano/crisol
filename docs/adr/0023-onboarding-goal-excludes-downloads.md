# ADR-0023: Onboarding goal: setup time excluding downloads

- Status: Accepted
- Date: 2026-12-14

## Context

The Definition of Done (ADR-0018, `docs/dod.md`) asked for an onboarding
path of under 15 minutes. The number was chosen arbitrarily. Measured on the
maintainer's connection (16.9 Mbit/s), the 8B model download alone took 40
minutes, and the Docker image pulls were not timed, so the goal depended on
the network and not on the project. Alternatives: keep 15 minutes and
document the download as a separate step; cap total time with a smaller
model only.

## Decision

The user decided (2026-12-14): onboarding is timed on a clean machine; every
step must work from the README without undocumented knowledge; the measured
total is recorded in the README; and the setup excluding downloads is under
2 minutes. Downloads (models, images) are reported with their size and
measured time, not capped. The first-run model is the small Qwen3-1.7B Q8_0
so the first download is short.

## Consequences

The DoD item no longer fails because of a slow connection. It must still be
measured on a clean machine before it is ticked; the image pulls and the
Docker install are still untimed. The README keeps the measured and
estimated download times next to each download command.
