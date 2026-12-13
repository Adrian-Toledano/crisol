# ADR-0003: llama.cpp + llama-swap as inference runtime

- Status: Accepted
- Date: 2026-12-13

## Context

The hardware is an RTX 4060 with 8 GB of VRAM, and the user wants the engine
that gets the most out of it, kept swappable. On this card the biggest
performance lever is MoE expert offload (`--n-cpu-moe`), plus quantized KV
cache, flash attention and exact context sizing. Published 8 GB results for
35B-A3B-class MoE models report roughly 4-9 to 33-40 tok/s from the expert
offload flag alone. These are blog numbers: measure them on the card with
`crisol bench`.

The user also wants no GPU use when idle.

Alternatives considered:

- Ollama. It does not expose per-model expert offload, and its
  per-request `keep_alive` is an engine-specific concept.
- `llama-server` router mode. It can load and unload models and
  `--sleep-idle-seconds` frees VRAM, but an open issue reports the idle
  child process stays attached to the GPU (about 600 MiB), and another
  reports GPUs not dropping to idle power after sleep.

## Decision

Run `llama-server` (llama.cpp) managed by `llama-swap`. llama-swap
terminates the `llama-server` process after a per-model `ttl`, which matches
the "no GPU when idle" requirement. Inference goes through one
OpenAI-compatible provider adapter, so only `ModelRuntime` (list, running,
unload) is engine-specific.

## Consequences

- Per-model launch flags are written by hand in
  `deploy/runtime/llama-swap.yaml`, and GGUF files are downloaded by hand.
  The convenience of Ollama's model library is lost; Phase 4 model
  management is meant to cover that gap.
- Switching engines means one new runtime adapter and a config change. The
  provider adapter works unchanged against llama-swap, a bare
  `llama-server`, Ollama's `/v1` or vLLM.
- The per-request `keep_alive` is not in `LLMProvider`. Batch jobs call
  `ModelRuntime.unload(model)` when they finish, which works on any engine.
- Router mode is to be re-evaluated later (backlog).
