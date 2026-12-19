# Backlog

Ideas that were deferred, each with one line saying why. Nothing here is
scheduled. Move an item into a phase in `docs/plan.md` when it is picked up.

- **Consider `qwen3-1.7b-q4_k_m` (Unsloth) as the first-run default.** It is
  documented in `docs/runtime.md` but not configured. Deciding needs a
  measured comparison with the Q8_0 (tok/s, VRAM, answer quality) and a check
  that `enable_thinking` works with its chat template.
- **Windows/macOS deploy artifacts.** The single target machine is Linux.
- **llama-server router mode instead of llama-swap.** Revisit when idle
  processes fully release the GPU.
- **Automatic flag sweeps / auto-tune.** Needs `bench` data first (capability 8).
- **LocalDeploy as a reference.** Hardware-aware model recommendation UX, for
  Phase 4.
- **AMD/Intel GPU detection.** No such hardware yet.
- **Pixel-level desktop automation.** DOM automation covers the job-form use
  case first.
- **`doctor` check for `#` in compose `cmd` blocks.** A comment inside a YAML
  block scalar leaks into the `llama-server` launch arguments.
- **Choose a license.** Deferred by the owner; there is no LICENSE file yet.
- **Multi-GPU support.** Crisol supports one GPU today (user decision).
  `HardwareProfile.gpus` is already a tuple; adding it means device selection
  in `doctor` and `bench`, per-GPU headroom and orphan-process checks,
  uniqueness and range validation of `GpuInfo` (index unique, used <= total;
  not enforced today), and llama-server `--device`/`--tensor-split` flags in
  `llama-swap.yaml`.
- **Execution-time measurement.** Time the calls of the runtime, the hardware
  detector, the provider and the `doctor` checks to find bottlenecks later;
  `bench` measures inference only.
- **Recovery for degraded hardware detection.** If
  `nvidia-smi --query-compute-apps` fails, the whole detection returns
  `gpus=()` today. Improve it: retry, keep the GPUs and mark compute processes
  as unknown (not empty) so the orphaned-process check cannot report a false
  "GPU idle", and add a recovery routine (for example
  `crisol runtime unload-all` or a container restart hint) when a leak is
  suspected.
- **Hidden (unlisted) llama-swap models.** A model hidden from `/v1/models`
  but running would break `running() ⊆ available()`. Do not use them in
  `llama-swap.yaml`; document it in `docs/runtime.md` (commit 27) and consider
  a `doctor` check. The existence of that setting in v280 was named by the
  reviewer and not verified in the source.
- **Per-call timeouts.** List calls 5 s and unload 60 s (decided now); revisit
  with the timing data.
- **Bench CSV column for the think switch.** `bench` honors `think` but the
  CSV does not record it, so runs with and without thinking look alike.
- **A real MoE model.** The `code-moe` placeholder was removed from the
  registry; `docs/examples/models-moe.yaml` shows the entry. Pick a GGUF
  (needs a model and license choice), add it and tune it with `bench`.
- **Reasoning text in history.** The thinking is never sent back in later
  turns (ADR-0021); revisit if a model needs it for quality.
- **Live check of `ttl: 0` and "/" in model ids.** Neither was verified
  against a real llama-swap v280.
- **Cold-start onboarding target (decided 2026-12-14, ADR-0023).** The goal
  is now the setup excluding downloads (under 2 minutes), timed on a clean
  machine, with the total recorded in the README; downloads are reported,
  not capped. The first-run model is the 1.7B Q8_0 (1.8 GB). Measured: the
  8B download took 2380.75 s (40 minutes, 16.9 Mbit/s); the 1.7B download took about 15 minutes (estimate was
  14.5 minutes); the Docker install and the
  image pulls (llama-swap 7.19 GB, open-webui 5.75 GB on disk) were not
  timed. Still to do: the clean-machine timed run.
- **Open WebUI follow-ups.** Check `crisol ui down` in detail, and measure
  whether the background-task switches let the ttl expire (`nvidia-smi`
  after a chat). The demo GIF for the README is deferred.
- **Reflection loop and `crisol server` (deferred).** Plan Phase 2 (commits
  28-40) and the server (42-46) wait: self-critique without verifier feedback
  may not help an 8B model, Qwen3 already thinks, and Open WebUI works with
  llama-swap directly. See ADR-0022 for what would reopen it.
