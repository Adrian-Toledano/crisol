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
- **Automatic flag sweeps / auto-tune.** Done as designed experiments in
  Phase 7 (`crisol tune`, ADR-0035); a search that needs no person (random or
  Bayesian) stays out.
- **LocalDeploy as a reference.** Hardware-aware model recommendation UX.
  Phase 4 (v0.4.0) shipped only the fit check of `model pull`; recommending
  models for the detected GPU is still open.
- **AMD/Intel GPU detection.** No such hardware yet.
- **Pixel-level desktop automation.** DOM automation covers the web-UI-testing
  use case first.
- **`doctor` check for `#` in compose `cmd` blocks.** A comment inside a YAML
  block scalar leaks into the `llama-server` launch arguments.
- **README rework: move details out, present the project better (asked 2026-12-19).**
  The README is 553 lines and mixes the pitch, the install steps, the usage and
  the whole architecture. Move the architecture section, the long command
  details and the troubleshooting into `docs/` (they already have homes in
  `docs/architecture.md` and `docs/runtime.md`), and keep the README as a short
  front page: what Crisol is, a screenshot or terminal example, a quickstart,
  the command list in one table, and links. Plan it with the user first (what
  stays, what moves, the tone) and do it after Phase 7's release commit, since
  that commit also edits the README.
- **Choose a license.** Deferred by the owner; there is no LICENSE file yet.
- **Multi-GPU support.** Crisol supports one GPU today (user decision).
  `HardwareProfile.gpus` is already a tuple; adding it means device selection
  in `doctor` and `bench`, per-GPU headroom and orphan-process checks,
  uniqueness and range validation of `GpuInfo` (index unique, used <= total;
  not enforced today), and llama-server `--device`/`--tensor-split` flags in
  `llama-swap.yaml`.
- **Execution-time measurement.** Time the calls of the runtime, the hardware
  detector, the provider and the `doctor` checks to find bottlenecks later;
  `bench` measures inference only. Done in v0.8.0: `crisol perf run|report|
  compare|profile` and `make perf-tooling`; first baseline in
  `docs/perf-baseline.md` (RTX 4060, N 1 to 7): `crisol --help`
  0.48 s, `doctor` 0.70 s, `doctor --deep` 4.3 s, load 1.4 s, unload 0.14 s,
  first token 39 ms, 107.8 tokens/s, first call after a swap 2.63 s and the
  second 0.18 s, fast suite 36 s. Still open: `cli.ui_start` has no row, and
  the timings of `make check`, `make mutate` and the CI jobs are not taken.
- **Recovery for degraded hardware detection.** If
  `nvidia-smi --query-compute-apps` fails, the whole detection returns
  `gpus=()` today. Improve it: retry, keep the GPUs and mark compute processes
  as unknown (not empty) so the orphaned-process check cannot report a false
  "GPU idle", and add a recovery routine (for example
  `crisol runtime unload-all` or a container restart hint) when a leak is
  suspected. Partly done in v0.4.0: `crisol runtime unload --all` exists and
  the orphaned-process hint names it; the retry and the "unknown" state are
  still open.
- **Hidden (unlisted) llama-swap models.** A model hidden from `/v1/models`
  but running would break `running() ⊆ available()`. Do not use them in
  `llama-swap.yaml`; document it in `docs/runtime.md` (commit 27) and consider
  a `doctor` check. The existence of that setting in v280 was named by the
  reviewer and not verified in the source.
- **Per-call timeouts.** List calls 5 s and unload 60 s (decided now); revisit
  with the timing data. Data (v0.8.0, `docs/perf-baseline.md`): `model list`
  0.52 s (limit 5 s), unload 0.14 s (limit 60 s), a swap 2.6 s; both limits
  are far above the measured times, so they cost nothing today. Not yet
  changed: the decision to lower them waits for a slower disk or a larger
  model, and for more than N 3.
- **Bench CSV column for the think switch.** `bench` honors `think` but the
  CSV does not record it, so runs with and without thinking look alike.
- **A real MoE model.** The `code-moe` placeholder was removed from the
  registry; `docs/examples/models-moe.yaml` shows the entry. Pick a GGUF
  (needs a model and license choice), add it and tune it with `bench`.
  Deferred again in Phase 6 (2026-12-19).
- **Lighter models for measurement runs (2026-12-20).** Phases 7 and 10 time
  and tune with the 1.7B and the 8B on the owner's personal PC. Look for
  smaller models (for example under 1B) so tuning and timing runs finish
  faster and leave the PC free. Needs a model and license choice.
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
- **Open WebUI follow-ups.** Check `crisol ui stop` in detail, and measure
  whether the background-task switches let the ttl expire (`nvidia-smi`
  after a chat). The demo GIF for the README is deferred.
- **Reflection loop (dropped) and `crisol server` (deferred).** Plan Phase 2
  (commits 28-40) is dropped (ADR-0034, 2026-12-19): it offers no benefit for
  us. The server (42-46) stays deferred (ADR-0022, Phase 8, relevant but low
  priority). `fastapi` and `uvicorn` were dropped in Phase 9; the
  "[P2, deferred]" items in the plan's folder structure were deleted.
- **`bench` with an unknown preset (resolved in v0.6.0).** `crisol bench
  --model <base>:<typo>` now checks the id against the registry before any
  request, so the failure is a short message and not llama-swap's.
- **Open WebUI default model and order, unverified.** Whether the model
  picker of Open WebUI starts on `default_model` and follows the order of
  `models.yaml` (which `model apply` writes in file order) has not been
  checked in the UI.
- **The orphaned-GPU check cannot tell llama-swap instances apart.** It sees
  a GPU held while no model runs; it cannot tell whether the holder is
  Crisol's llama-swap, another one or an unrelated process.
- **`apply` validation only finds the Compose container.** `model apply`
  validates through the Compose service `llama-swap` of
  `deploy/runtime/compose.yaml`. A llama-swap started another way (another
  Compose project, a plain `docker run`) is not found, and `apply` writes
  the file and says "NOT validated".
- **Not verified on a real server (v0.4.0).** `model_download: hub`, a gated
  Hugging Face repo with a token, `model pull --force`, models larger than
  the 0.6B and 1.7B used so far, and a ttl expiring. The paths run on
  2026-12-18 are listed in `docs/runtime.md`.
- **Remote / client-server access.** Crisol is localhost-only (ADR-0029).
  Serving other machines needs a non-loopback bind, `apiKeys` in llama-swap,
  an `api_key` secret read by `crisol`, TLS and a firewall rule; see
  ADR-0029 for the list. Phase 5 keeps the door open (it reads `base_url`).
  Placeholder: plan Phase 8, deferred (API keys deferred by the user,
  2026-12-18).
- **Other editor clients.** Cline and Roo Code were left out of Phase 5a,
  which covers Continue.dev and the Copilot Chat custom endpoint
  (`docs/research/phase-5-editor-integration.md`).
- **Small model for PCs without a GPU (autocomplete, integrated graphics).**
  A small model that runs on integrated graphics or CPU, so machines without a
  GPU can use editor autocomplete. Needs a CPU/Vulkan llama-swap image and a
  model and license choice. Deferred from Phase 6 (2026-12-19): this machine
  has an Intel UHD Graphics 630 with a working Mesa Vulkan driver (checked with
  `lspci` and `vulkaninfo`). It would need a Vulkan llama-swap image, device
  access in the container and a second `HardwareDetector` adapter beside
  `nvidia_smi.py`. Unmeasured whether it beats the CPU.
- **A two-level model/preset dropdown in the editor.** Continue is not known
  to offer one (unverified); 5a prints one flat list with names such as
  "Qwen3 8B · long".
- **Agent project: the model acts on the PC (separate; dropped from Crisol 2026-12-21).**
  Moved out of Crisol (ADR-0031, addendum 2026-12-21). Covers web, programs and the terminal; the first idea was QA automation for web apps, built on
  Crisol. It would use Crisol only through the OpenAI-compatible endpoint
  (`http://127.0.0.1:8080/v1`) and bring its own tool loop, Playwright MCP
  (Node.js), approvals, audit and test data. Security and human oversight
  apply to that project: an allowlist, a human approving irreversible
  actions, an audit log, and personal or test data kept local. First check whether an
  existing agent or browser-automation tool (Open WebUI tools, an open-source
  browser agent) already works with Crisol as the model server (UNVERIFIED).
  Reference: `docs/research/phase-5b-tool-loop.md`.
- **A generic `connect` output (2026-12-21).** One output (base URL, key placeholder,
  model ids and presets, as environment variables) that any OpenAI-compatible client can
  use, so a tool needs no connector of its own. Named connectors (Cline, Zed, Aider, JetBrains)
  are built only for programs the user actually runs; their config formats are unverified.
  Roo Code is skipped (its repository is archived, `docs/research/phase-5-editor-integration.md`).
- **A documented endpoint contract (2026-12-21).** Other tools build on the endpoint
  `http://127.0.0.1:8080/v1`; write down what Crisol guarantees (model ids, presets, tool
  calls, streaming) and test it.
- **Agent tool-use quality per model and preset (2026-12-21).** Measure it with
  `crisol bench eval --suite bfcl` on the 1.7B, its agent preset and the 8B (needs the GPU,
  Phase 11).
- **Tool-call support in `LLMProvider`.** Built in Phase 6 Step 2
  (`ChatRequest.tools`, `ToolCall`, the reply's `tool_calls`), because the BFCL
  items needed it. A Crisol tool loop is still not built (P4, ADR-0031).
- **Tool-selection eval (Phase 6, Step 2).** Partly done: `crisol bench eval
  --suite bfcl` scores 40 copied BFCL items (Apache-2.0, `config/bench/bfcl/`)
  for the right function and arguments, through the endpoint and `tools`.
  Still open: running it on the default model with its agent preset and the 8B
  on the user's GPU, the BFCL rules not yet ported (see `bfcl.py`), and more
  categories than `simple_python` and `multiple`.
- **Run the full real eval (deferred 2026-12-19, ADR-0033; moved to Phase 11,
  on a separate computer, 2026-12-20).** Too slow with
  thinking on (one entry takes 30 to 60 minutes or more). Done so far: the
  1.7B base with thinking on (full), and a short thinking-off run
  (`--no-think --limit 20`) of the 1.7B, its agent preset and the 8B. Still
  open: the full thinking-on run of the preset and the 8B. With the GPU free:
  `crisol bench eval -m qwen3-1.7b-q8_0 --presets --limit 20` and
  `crisol bench eval -m qwen3-8b-q4_k_m --limit 20`, or `--no-think` for a
  faster pass (not comparable with thinking-on scores); then
  `crisol bench eval report` and fill the table in `docs/runtime.md`.
- **`bench eval` progress per item (done 2026-12-19).** It prints one line
  per finished item (`ifeval 12/97 ifeval-136 passed`) and asks before a run
  of more than 60 items per model (`--yes` skips it).
- **The log prints the summary of an entry only when the entry ends.** A run
  that is stopped halfway shows nothing in the terminal, although the rows
  already written stay in `eval.csv`. The per-item lines now show progress,
  but the rows of an entry are still saved only when it ends, and the pass
  count per suite is still printed only then.
- **Quality evals (cut from Phase 6, 2026-12-19).** lm-evaluation-harness
  (`api` extra, separate environment; optional external cross-check),
  perplexity and KL divergence (they do not rank different models). Pointers:
  `docs/research/tuning-and-benchmarks.md` sections 5.2-5.4 and
  `docs/research/phase-6-benchmarks.md`.
- **`llama-bench` as a manual cross-check.** Run by hand to compare with
  `crisol bench`; never in tests, because it bypasses llama-swap and presets.
- **An authored tool or format test set.** Only if the user decides it, after
  Step 2 of Phase 6 fails to copy public items (license or format).
- **Continue agent edits (maxTokens).** Tried 2026-12-19 in a real VS Code
  session. `crisol connect continue --presets --write` wrote
  `~/.continue/config.yaml` with 3 models (Qwen3 1.7B, Qwen3 1.7B · agent,
  Qwen3 8B); the Continue extension loaded them and chat with Qwen3 1.7B
  worked (reply in 0.9 s). Agent mode failed with both "Qwen3 1.7B" and
  "Qwen3 1.7B · agent": "Error streaming edit diffs: Token limit reached.
  File/range likely too large for this edit". The preset has the bigger
  window, so the context window is not the cause. Hypothesis, UNVERIFIED: the
  reply is cut at Continue's default output cap (the generated config has no
  `maxTokens`) while Qwen3 spends tokens thinking; or a 1.7B model cannot
  produce Continue's diff format. A test that was offered and not run: add
  `maxTokens: 8192` under `defaultCompletionOptions`. Edit, apply and Qwen3 8B
  as chat or autocomplete were not tried. The user is not pursuing Continue
  now. If wanted later: test `maxTokens` by hand first; if it works, have
  `connect continue` emit `maxTokens` in `defaultCompletionOptions` (a code
  change with its own commit); otherwise record that a 1.7B model is not
  reliable for Continue edits and try the 8B.
- **Phase 9: consolidation review.** Read the whole codebase and remove
  repeated or unused code, ports, options and docs, in behavior-preserving
  commits. Draft plan in `docs/plan.md` (Phase 9, commits 176-206, `v0.9.0`);
  runs after Phase 10 so its effect is measured against the Phase 10 baseline.
- **Phase 10: performance measurement of the project.** Find the bottlenecks
  (CLI timings, model load and swap, tokens/s, VRAM, test and CI time) before
  optimizing. Draft plan in `docs/plan.md` (Phase 10, commits 207-246, released as `v0.8.0`).
- **Phase 7 open points (2026-12-20).** Built and tested on fakes; the slow
  live test passed on the real GPU in 16 s (after the reload fix 50c3283).
  - `run_feasibility` (the fit estimate of the worst corner) is built but
    `tune run` does not call it.
  - `tune run` and `tune noise` print only the measured responses, not the
    estimates.
  - The table of KV bytes per element is written twice (the fit check and the
    tuning estimate); merge them.
  - `Experiment.baseline` cannot be loaded from the file yet.
  - A failed run is not retried automatically; run the block again to resume.
  - Review notes, known limits of the analysis (see `docs/runtime.md`): the
    pure error ignores the block term (safe direction, can hide effects;
    candidate: include the block in the error estimate); the keep rule
    |t| >= 2 differs from the exact-t effect bar; the quality guard at 20
    items vetoes only large losses; the verdict compares a 3-run mean with a
    single-observation interval; the block is a numeric column.
  - Mutation survivors left after the final round:
    `docs/research/phase-7-mutation-backlog.md`.
- **Progress and time estimate for mutation runs (asked 2026-12-20).**
  `make mutate` and the `mutation-checker` agent give no progress indicator
  and no duration estimate: one run took over an hour, and a stalled agent
  could not be told from a slow one. Wanted: a progress line (modules done
  of total, mutants tested of total, elapsed time, and the time left
  estimated from the rate so far), a per-module timing log, and a documented
  typical duration per module size (for example: a small module takes under
  a minute, the 58-module first pass over an hour). Decided (user,
  2026-12-20): it goes in Phase 10 (performance measurement), together with a
  probe of the slowest tests and the suite totals, because tests are a
  first-class part of the project and their speed sets how fast we can
  iterate (see the candidate additions in the plan, Phase 10). Not
  implemented yet.
- **BFCL scoring limits (phase-7b-checks.md, section 2).** A nested object
  cannot be an accepted answer (`AnswerValue` has no dict; the 40 shipped
  items have none), and a function with no parameters is untested because no
  shipped item has one. Both need a dict case or a new item before such items
  are added. Open limits; no code change planned.
- **Energy of short requests reads low (phase-7b-checks.md, section 3).** The
  power reading is smoothed over about 2.4 s, so a decode under 10 s misses
  part of the power rise. `tune plan` warns about it; the value is not
  corrected, and leaving short requests out of the median (option 2) is open
  for a decision. Open limit.
- **Later tuning versions (unlocked by Phase 7).** Sampling settings (their
  own design; quality is too noisy at 20 items), response-surface and
  steepest-ascent designs, a weighted desirability score, more models than
  `qwen3-1.7b-q8_0`, and the power limit by hand (needs root, out of scope).

- Make the foreign-memory limit relative to the reading at the start of the
  sitting, instead of a fixed number (needs a plan decision).

## Done

- Phase 7, `crisol tune` (v0.7.0): designed experiments for server settings,
  the `GpuSensor` port and power reading (ADR-0035).
- `connect continue --write` and `connect copilot --write` (plan commit 79 and
  an addition to the plan, Phase 5a checkpoint A): merge into the editor's
  file with a backup, a checked temp file and an atomic swap; named VS Code
  profiles are not detected and a JSONC `chatLanguageModels.json` is refused.
- Phase 4, model management (v0.4.0): `model list|show|pull|add|set|remove|apply`,
  `runtime status|unload`, presets, the generated llama-swap config, the
  `ModelStore` port and the two doctor model checks.
- `crisol ui` waits (up to 30 s) for Open WebUI before opening the browser
  (released in v0.4.1).
- Open WebUI on llama-swap (v0.3.0) and the doctor checks for it.

## Tests must not depend on `CRISOL_*` variables in the shell

Found 2026-12-20 while timing the fast suite: with `CRISOL_PROVIDER`, `CRISOL_RUNTIME`,
`CRISOL_REGISTRY` and `CRISOL_HARDWARE` set (as a real GPU run needs), at least
`tests/unit/config/test_settings.py::test_registry_settings_default_to_the_fake_and_the_repo_file`
fails. Fix: an autouse fixture that removes every `CRISOL_*` variable for unit tests, with a
test that proves it. Phase 9 candidate (test review).

## Speed-up candidates from the Phase 10 baseline

Done in v0.8.1: the tune-flow test (10.1 s to 0.46 s, it no longer really sleeps) and the
start-up lazy import (`cli.help` 0.51 s to 0.26 s, `cli.version` 0.44 s to 0.20 s). The
remaining start-up (about 0.2 s) is typer, rich and click themselves. Still open: tests with
real short sleeps could use a fake clock. Measure with `crisol perf profile tests` and
compare with `crisol perf compare`.

## A process-kill test that does not prove the group kill

Found by a coder during v0.8.1:
`test_runner_kills_the_whole_group_on_timeout` (`tests/unit/scripts/test_perf_tooling.py`)
still passes when `killpg` is replaced by `process.kill()`, because `communicate()` waits for
the orphan anyway. Strengthen it: a test that asserts the grandchild is dead without waiting
for it.
