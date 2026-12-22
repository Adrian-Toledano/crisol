# ADR-0039: The CPU backend is an explicit opt-in

- Status: Accepted (2026-12-21)
- Date: 2026-12-22

## Context

Crisol runs models only with llama.cpp CUDA on an NVIDIA GPU. A machine
without that GPU can only use the fake provider. The owner asked for models
that run on the CPU, aimed at a light model (`docs/research/light-models.md`).
Owner decisions (2026-12-21/22):

- CPU first. Integrated graphics (Vulkan) stays a future option, so the
  backend must be a setting and not a hard-coded assumption.
- The light model is chosen from measurements on the owner's CPU (BFCL and
  IFEval with `crisol bench eval`), not from the estimates in the note.
- The default provider stays the fake provider. The CPU backend is not a
  fallback and does not change the no-GPU path of the install docs: someone
  who knows what it does turns it on.
- The light model must be small enough to be the opt-in default for CPU use.

Alternatives considered: Vulkan first (hardware and driver differences per
machine, more risk); both at once (about two batches of work, more
combinations); CPU as the automatic fallback (rejected by the owner).

## Decision

Add a `backend` setting (`cuda` by default, `cpu` opt-in; later `vulkan`).
With `cpu`, the runtime uses the llama-swap CPU image, the model flags carry
no GPU assumptions, and the hardware detector reports system RAM with no GPU
as a normal result, not an error. The default provider and the default
backend do not change.
The fit check of `crisol model pull` uses 80 percent of the total RAM as the
budget on the CPU backend (the owner left the figure to the design).

## Consequences

- Easier: a machine without an NVIDIA GPU can run a real model, and Vulkan
  later is one more value of the same setting plus an image.
- Harder: tune, perf and doctor get a no-GPU path; the perf baselines stay
  NVIDIA numbers and a CPU run needs its own rows.
- Verified (2026-12-22, `docker manifest inspect`): the CPU image tags
  `v280-cpu-b13119` and the floating `cpu` exist.
- Open question (stop point): the hardware result for "no GPU" needs no new
  port if `HardwareProfile.gpus == ()` plus `ram_total_mb` is enough. The
  note suggests a "shared memory" field for the iGPU case. That is a change
  to a port entity and would need its own ADR; it is left out of Phase 13
  because the CPU case does not need it.
- Measured (2026-12-21, commit 278, i7-8700, 6 threads): Qwen3.5-0.8B Q4_K_M
  decodes at 41.3 tok/s (BFCL 9/20, IFEval 15/30, GSM8K 17/30); Qwen3.5-2B
  19.7 tok/s (14/20, 21/30); Qwen3-1.7B Q8_0 14.2 tok/s (18/20, 22/30). The
  light model is Qwen3.5-0.8B (Apache-2.0), small and fast enough to be the
  opt-in default for CPU use, as the decision required; the 2B is the
  better-quality option, the 1.7B the zero-download fallback. Details in
  `docs/research/light-models.md`, section 6.
