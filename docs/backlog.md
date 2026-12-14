# Backlog

Ideas that were deferred, each with one line saying why. Nothing here is
scheduled. Move an item into a phase in `docs/plan.md` when it is picked up.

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
- **Real model for `code-moe`.** `llama-swap.yaml` keeps the
  `<moe-30b-a3b>` placeholder; pick a GGUF (needs a model and license
  choice) and tune it with `bench`.
- **Reasoning text in history.** The thinking is never sent back in later
  turns (ADR-0021); revisit if a model needs it for quality.
- **Live check of `ttl: 0` and "/" in model ids.** Neither was verified
  against a real llama-swap v280.
- **Cold-start onboarding target.** Measured: the 5 GB model download took
  2380.75 s (about 40 minutes, about 2.1 MB/s) on the maintainer's connection;
  SHA-256 matched. Setup without the download is under a minute warm. The
  Docker install and the image pulls (llama-swap 7.19 GB, open-webui 5.75 GB
  on disk) were not timed. So the 15-minute DoD item is not met here, and
  the cause is the network, not the code. Options for the maintainer to
  decide (none chosen): re-define the target as "excluding the model
  download"; offer a smaller default model for the first run; keep the target
  and document the download as a separate, slow step.
- **Open WebUI follow-ups.** Check `crisol ui down` in detail, and measure
  whether the background-task switches let the ttl expire (`nvidia-smi`
  after a chat). The demo GIF for the README is deferred.
- **Reflection loop and `crisol server` (deferred).** Plan Phase 2 (commits
  28-40) and the server (42-46) wait: self-critique without verifier feedback
  may not help an 8B model, Qwen3 already thinks, and Open WebUI works with
  llama-swap directly. See ADR-0022 for what would reopen it.
