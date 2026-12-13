# ADR-0019: Unknown model id on unload raises ModelNotFound

- Status: Accepted
- Date: 2026-12-13

## Context

Plan §3 says `ModelRuntime.unload(id)` and `unload_all()` are idempotent.
llama-swap v280 answers 404 for an unknown id on
`POST /api/models/unload/{id}`. For a known model that is not running, the
source suggests it answers 200; this is unverified, read from the source only.

Alternatives considered:

- Silent no-op for unknown ids. It follows the plan literally but hides
  typos in model ids.
- Noting the behavior only in the docstring. It would not be recorded as a
  decision.

## Decision

`unload(id)` with an unknown id raises `ModelNotFound`, consistent with
`LLMProvider`. Unloading a known model that is not running is a no-op.
`unload_all()` is always idempotent.

## Consequences

- Callers (bench, `doctor`, `crisol runtime unload-all`) must handle
  `ModelNotFound`.
- The mapping "404 means unknown model" and the 200 for an idle known model
  must be re-verified against a live server. The test fixtures are built from
  the v280 source.
- This narrows the plan's idempotence wording for `unload(id)`: it holds for
  known models only.
