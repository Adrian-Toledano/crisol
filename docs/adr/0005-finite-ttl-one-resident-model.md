# ADR-0005: Finite TTL, one resident model

- Status: Accepted
- Date: 2026-12-13

## Context

The user wants the GPU free when nothing is being asked. With Ollama this was
a per-request `keep_alive`; with llama-swap (ADR-0003) residency is runtime
policy. A model with no `ttl`, or `ttl: 0`, never unloads. Concurrent models
(llama-swap groups) hold VRAM at the same time and block GPU idle.

## Decision

Every model in the llama-swap config has a `ttl` (default 900 seconds). There
are no llama-swap groups, so one model is resident at a time. The domain has
no request-level residency field: `LLMProvider` does not carry `keep_alive`.
Batch jobs release the GPU by calling `ModelRuntime.unload_all()`.

## Consequences

- `crisol doctor` warns when a model has no ttl ("Model never unloads; set
  ttl (ADR-0005)") and when more than one model is running.
- A request for a different model first unloads the resident one, so
  switching models costs a reload.
- The first request after the ttl expires pays the model load time.
