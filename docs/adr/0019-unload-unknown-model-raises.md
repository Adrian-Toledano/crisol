# ADR-0019: Unknown model id on unload raises ModelNotFound

- Status: Accepted
- Date: 2026-12-13

## Context

Plan §3 says `ModelRuntime.unload(id)` and `unload_all()` are idempotent.
llama-swap v280 answers 404 for an unknown id on
`POST /api/models/unload/{id}`. For a known model that is not running it
answers 200, and `unload_all` with nothing loaded also answers 200. All three
were confirmed against a live v280 server on 2026-12-13.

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
  were confirmed against a live v280 server on 2026-12-13 (unknown id: 404,
  known idle: 200, idempotent unload-all: 200) by the live contract cases.
- This narrows the plan's idempotence wording for `unload(id)`: it holds for
  known models only.
