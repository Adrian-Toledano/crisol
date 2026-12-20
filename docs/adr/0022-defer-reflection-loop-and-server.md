# ADR-0022: Defer the reflection loop and the wrapper server

- Status: Accepted; partly superseded by [ADR-0034](0034-drop-the-reflection-loop.md) (the reflection loop is dropped; the server part stays deferred)
- Date: 2026-12-13

## Context

Phase 2 (plan commits 28-40) builds a reflection loop: generate, critique,
refine, verify. Phase 3 first planned to publish it as `reflect/<alias>`
models through an OpenAI-compatible wrapper server, so Open WebUI could use
it.

- Self-critique without feedback from a verifier may not help on an 8B local
  model (plan P7). Nothing has been measured yet, and the evals that would
  measure it are part of Phase 2 itself.
- Qwen3 thinks before it answers (ADR-0021), so the model already reasons
  internally.
- Open WebUI works with llama-swap directly: llama-swap lists its configured
  models on `/v1/models`, so chat and model switching need no wrapper.
- The server existed only to publish the `reflect/*` models. Without the
  loop it has nothing to serve.

Alternative considered: build Phase 2 first and measure. It costs about 13
commits plus a sandbox, a run store and an eval set before the first
measurement of whether the loop helps.

## Decision

Defer Phase 2 and the server. Do not remove them: the plan keeps the commit
numbers and titles, marked "(deferred)". Phase 3 without the server ships as
v0.3.0: `YamlModelRegistry` (41), Open WebUI on llama-swap (47), `crisol ui
start|stop|open` (48), `doctor` checks for Open WebUI (49), polish and release
(50). The command and files that were named `serve` are named `server`:
`crisol server`, `cli/server.py`, `crisol-server.service`.

## Consequences

- No `reflect/*` models, no eval harness (`crisol loop eval`), no
  `CodeSandbox`, no `RunStore` for now. The `RunStore` port waits for its
  first consumer (plan P4).
- Commits 28-40 and 42-46 stay in the plan and keep their numbers. If Phase
  2 is picked up, it ships as v0.4.0 or later, and the server comes with it.
- The `doctor` check for the server waits for the server.
- Open WebUI sends background requests (title and tag generation) straight to
  llama-swap; the note in `docs/runtime.md` still applies.

## What would reopen it

- A hand-made measurement (a few coding tasks with objective checks, run
  single-shot and with a manual critique pass) that shows the loop helps on
  the local models.
- A larger model or a second GPU, which changes what self-critique can do.
- A need for a Crisol-specific model endpoint that llama-swap does not give.
