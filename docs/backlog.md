# Backlog

Ideas that were deferred, each with one line saying why. Nothing here is
scheduled. Move an item into a phase in `docs/plan.md` when it is picked up.

## Priority (owner, 2026-12-21)

Decide first, then build. The decision note is `docs/research/light-models.md`.

- **PRIORITY 1: run LLMs on integrated graphics or on the CPU (targeted at
  light models).** Today Crisol needs an NVIDIA GPU (CUDA image, `nvidia-smi`
  detection, GPU-based tune and doctor). Goal: a machine without one can run a
  light model. **Decide CPU only vs integrated graphics only vs both first**
  (and on which one the light model runs) before implementing. Unmeasured
  whether the integrated graphics beats the CPU (the backlog checked this
  machine: Intel UHD Graphics 630, Mesa Vulkan works). Replaces the old items
  "Small model for PCs without a GPU" and "Lighter models for measurement
  runs" (smaller models, for example under 1B, also make tuning and timing
  runs on the owner's PC faster).
- **PRIORITY 2: pick a light model that runs on CPU or integrated graphics and
  make it the project's default.** Needs the model and licence choice (Apache-2.0
  preferred; candidates in the note, Qwen3-1.7B suggested). Until a GPU is
  detected the provider stays the fake one (owner, 2026-12-21).

## Consolidation phase after Phase 14 (owner idea, 2026-12-22)

Like Phase 9 (the consolidation review, v0.9.0): no new feature, code and
documentation both. It follows the "test what has never run" pass below and is
meant to repeat every few phases.

- **Code, the Phase 9 method.** A read-only review of the whole code base
  writes a findings file the owner reads; only the findings he approves become
  behavior-preserving refactor commits, each through the usual tests, mutation
  and docs checks. Phases 10 to 14 added a lot of code fast (perf, router,
  CPU backend, faster evals): look for duplicated helpers, long functions,
  unused code and modules that grew past their purpose. No feature, no new port.
  It ends by re-running `crisol perf` and `crisol perf compare` against the
  baseline, so the effect is a number, not a belief (needs a GPU window, asked
  first). The Phase 9 method is in `docs/plan.md`, section "Phase 9".
- **Documentation freshness, enforced by tests, not by memory.** A fast test
  (standard library only, no new dependency) that fails when the docs go stale:
  every `crisol ...` command quoted in a doc exists in `--help`; every file path
  in a doc exists; the counts the docs state (doctor checks, bundled eval
  questions) match the code; each ADR in the index exists and has a status.
- **A full `docs-auditor` pass over all the docs**, not only the ones a phase
  changed.
- **Tidy:** group the CHANGELOG entries by phase; fix ADR statuses (Proposed
  becomes Accepted once built); check the old backlog items against the code;
  remove dead code and unused fixtures; look at mutation survivors left over.
- **Then the README review and the quiz** (owner), with the quiz questions in
  `docs/research/quiz-questions.md`.

## Priority after Phase 13 and Phase 14 (owner, 2026-12-22)

**Test what has never run for real.** Once Phase 13 and Phase 14 are done (and
the quickstart clean-machine test below), spend a pass on real-machine checks of
things that are merged but were only tested with fakes or stubs. Each one is
listed here so it stays on the radar. The README review and the quiz come after
this pass.

- Three-command quickstart (`install.sh`, `quickstart.sh`) on a clean machine:
  the real download prompt, `git pull` on a real remote, the image pulls.
- `crisol runtime recover` against a real stack (never run live).
- The perf foreign-GPU baseline (limit `min(1000, baseline+300)`): the "300 run
  live, 1000 not" statement in `docs/runtime.md`.
- The automatic retry of a failed `tune` run on transient errors.
- The router in real use: `crisol chat --model auto` in a long conversation,
  and a short eval of `auto` once Phase 14 exists.
- The CPU backend end to end on a machine without an NVIDIA GPU (Phase 13).
- The items already listed under "Not verified on a real server": `model_download:
  hub`, a gated Hugging Face repo with a token, `model pull --force`, models
  larger than 1.7B in the download path, a ttl expiring; Open WebUI default
  model (browser part).
- README rendering on GitHub and the GIF pacing.

## Router follow-up: more signals (owner, 2026-12-22)

Built on branch `feat/router-signals` (both signals, dry run included); the
measurement of a real rule set on the quick sample is still to do.

After Phase 14 (so a rule can be tested in minutes), add two rule signals to
the model router (ADR-0038), both pure functions of the request with no model
call:

- **A word rule** (`prompt_contains`): route to the bigger model when the
  message contains listed phrases, for example "at least", "without using",
  "exactly", "in all lowercase", "format as". Aimed at instruction-heavy
  prompts, where the 8B beat the 1.7B on IFEval. Risk: the phrases must not be
  written by reading the eval items; check the rule on items that were not used
  to choose the phrases.
- **A tools rule** (`has_tools`): route to a chosen model when the request
  defines tools. On BFCL the 1.7B and the 8B scored the same, so measure before
  assuming a gain.

Left out on purpose: an explicit hint such as `@big`. When the owner wants to
pick the model, he passes `--model` himself.

## Priority (owner, 2026-12-22)

- **HIGH PRIORITY: faster, shorter evals.** The full eval suites take too long
  on the owner's PC (the 8B IFEval alone took about 38 minutes, GSM8K about 25).
  Find a way to measure a model in a few minutes: a fixed smaller sample per
  suite with a stated margin of error, early stopping, fewer or shorter
  prompts, and a quick mode for routine checks (the full run stays for
  releases). This also unblocks the router eval (Phase 12, commit 269) and the
  CPU model measurement (Phase 13).
- **After Phase 13: licence notice in `crisol model pull`.** Print the licence
  of the model from its card before downloading and ask to continue; models
  that are not on the checked list (Apache-2.0 or MIT) get a plain warning that
  the licence is the user's responsibility. Open a PR for it once Phase 13 is
  released (owner, 2026-12-22).
- **HIGH PRIORITY: test the three-command quickstart on a real clean
  machine** (owner, 2026-12-22). `install.sh` and `quickstart.sh` are merged but
  tested only in a sandbox with stubbed tools: never run on a clean machine,
  never with the real download prompt, never with `git pull` on a real remote.
- **HIGH PRIORITY: full real-path quickstart test, one dedicated window**
  (owner, 2026-12-21). The throwaway-container test (fresh clone, `uv`
  install, `install.sh`, `quickstart.sh --dry-run` and `--yes` with the fake
  provider fallback, the ask-first prompts) runs right after the v0.12.0 tag
  inside the 10 minutes of CPU the owner granted. What it cannot cover needs
  one separate window of about 30 minutes on a quiet evening, with the owner's
  yes to three things: the 1.8 GB model download (about 3 GB of disk), a short
  real GPU load (needs a time limit), and Open WebUI down for about a minute
  while the real stack is replaced and restored (the script starts a stack on
  ports 3001 and 8080, which the running stack holds). Checks: the real
  download prompt and the sha256 check, image pulls, `docker compose up`, a
  chat through Open WebUI, `crisol doctor`, and `git pull` on a real remote.
  Do not leave this pending: ask the owner for the window as soon as the
  v0.12.0 release is done.
- **Quickstart clean-container test, result (2026-12-22, no GPU, no Docker,
  45 s):** all 9 steps passed (dry runs, `install.sh` twice with identical
  state, `quickstart.sh --yes` on the fake provider, `crisol version`, `chat`,
  `doctor` 6 pass / 11 warn / 0 fail, bad option exit 2). Rough edges to fix:
  `uv` has no install command in the README or `docs/install.md` (only a
  link); `docs/install.md` still describes the old manual flow and says the
  clean-machine run is still to do; the README says "three commands" over a
  block that has four lines; `crisol --version` is not an option (only
  `crisol version` works); on a re-run `install.sh` lists `uv sync --locked`
  under "Done" although nothing changed. Not covered: real GPU, Docker, the
  download, `git pull` on a real clone (the repository is private, so an
  anonymous clone gives 404, as expected until it is public).

## Priority (user, 2026-12-21)

Do this before the other items. The plan is agreed (`docs/research/model-router.md`); it is being built as Phase 12.

- **PRIORITY: a model router (asked 2026-12-21).** Choose the right model for
  the task automatically (for example a small model for short chat and
  autocomplete, a larger one for code or long answers). Open questions for the
  plan: where the choice is made (a Crisol layer in front of the endpoint, or
  llama-swap), what decides it (a rule on request size, the preset, a tag, or a
  small classifier model), how it stays inside the connector line of ADR-0031
  (the router picks a model for a request, it never lets model output act on the
  machine), the VRAM cost of swaps (a swap takes 2.6 s) and how to measure that
  it picks well (the eval harness). Not to be confused with "llama-server
  router mode" below, which is about replacing llama-swap.

The README rework and the license were done in v0.9.4 and v0.9.5.

## Other items

- **Windows/macOS deploy artifacts.** The single target machine is Linux.
- **llama-server router mode instead of llama-swap.** Revisit when idle
  processes fully release the GPU.
- **Automatic flag sweeps / auto-tune.** Done as designed experiments in
  Phase 7 (`crisol tune`, ADR-0035); a search that needs no person (random or
  Bayesian) stays out.
- **AMD/Intel GPU detection.** No such hardware yet.
- **Pixel-level desktop automation.** DOM automation covers the web-UI-testing
  use case first.
- **Multi-GPU support.** Crisol supports one GPU today (user decision).
  `HardwareProfile.gpus` is already a tuple; adding it means device selection
  in `doctor` and `bench`, per-GPU headroom and orphan-process checks,
  uniqueness and range validation of `GpuInfo` (index unique, used <= total;
  not enforced today), and llama-server `--device`/`--tensor-split` flags in
  `llama-swap.yaml`.
- **Execution-time measurement.** Time the calls of the runtime, the hardware
  detector, the provider and the `doctor` checks to find bottlenecks later;
  `bench` measures inference only. The tooling is done (v0.8.0, see Done).
  Still open: `cli.ui_start` has no measured row (the probe refuses without
  the stack), and the timings of `make check`, `make mutate` and the CI jobs
  are not taken.
- **Live check of `ttl: 0` and "/" in model ids (done 2026-12-22).** `ttl: 0`
  never unloads and a "/" in an id works against llama-swap v280 (see
  `docs/runtime.md`). Only a `ttl: 0` model unloaded by a swap is untested.
- **Cold-start onboarding target (decided 2026-12-14, ADR-0023).** The goal
  is now the setup excluding downloads (under 2 minutes), timed on a clean
  machine, with the total recorded in the README; downloads are reported,
  not capped. The first-run model is the 1.7B Q8_0 (1.8 GB). Measured: the
  8B download took 2380.75 s (40 minutes, 16.9 Mbit/s); the 1.7B download took about 15 minutes (estimate was
  14.5 minutes); the Docker install and the
  image pulls (llama-swap 7.19 GB, open-webui 5.75 GB on disk) were not
  timed. Still to do: the clean-machine timed run.
- **Before Phase 15, housekeeping (owner, 2026-12-22): Open WebUI follow-ups.** Check `crisol ui stop` in detail, and measure
  whether the background-task switches let the ttl expire (`nvidia-smi`
  after a chat).
- **Reflection loop (dropped) and `crisol server` (deferred).** Plan Phase 2
  (commits 28-40) is dropped (ADR-0034, 2026-12-19): it offers no benefit for
  us. The server (42-46) stays deferred (ADR-0022, Phase 8, relevant but low
  priority). `fastapi` and `uvicorn` were dropped in Phase 9; the
  "[P2, deferred]" items in the plan's folder structure were deleted.
- **`bench` with an unknown preset (resolved in v0.6.0).** `crisol bench
  --model <base>:<typo>` now checks the id against the registry before any
  request, so the failure is a short message and not llama-swap's.
- **Open WebUI default model and order (API checked 2026-12-22).** The picker
  is alphabetical (llama-swap sorts `/v1/models`) and Crisol sets no default
  model in Open WebUI. Unverified, needs a browser: whether the new-chat page
  preselects the default. Owner decision: add `DEFAULT_MODELS` to
  `compose.yaml` (a small code change)?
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
- **Quality evals (cut from Phase 6, 2026-12-19).** lm-evaluation-harness
  (`api` extra, separate environment; optional external cross-check),
  perplexity and KL divergence (they do not rank different models). Pointers:
  `docs/research/tuning-and-benchmarks.md` sections 5.2-5.4 and
  `docs/research/phase-6-benchmarks.md`.
- **`llama-bench` as a manual cross-check.** Run by hand to compare with
  `crisol bench`; never in tests, because it bypasses llama-swap and presets.
- **An authored tool or format test set.** Only if the user decides it, after
  Step 2 of Phase 6 fails to copy public items (license or format).
- **Phase 7 open points (2026-12-20).** Built and tested on fakes; the slow
  live test passed on the real GPU in 16 s (after the reload fix 50c3283).
  - Review notes, known limits of the analysis (see `docs/runtime.md`): the
    pure error ignores the block term (safe direction, can hide effects;
    candidate: include the block in the error estimate); the keep rule
    |t| >= 2 differs from the exact-t effect bar; the quality guard at 20
    items vetoes only large losses; the verdict compares a 3-run mean with a
    single-observation interval; the block is a numeric column.
  - Mutation survivors left after the final round:
    `docs/research/phase-7-mutation-backlog.md`.
- **Later tuning versions (unlocked by Phase 7; owner 2026-12-22: keep, nice to have, low priority).** Sampling settings (their
  own design; quality is too noisy at 20 items), response-surface and
  steepest-ascent designs, a weighted desirability score, more models than
  `qwen3-1.7b-q8_0`, and the power limit by hand (needs root, out of scope).


## Low priority (user, 2026-12-21)

Kept, not scheduled. Continue is parked: the owner is not pursuing it.

- **A real MoE model (owner, 2026-12-22: after Phase 15).** The `code-moe` placeholder was removed from the
  registry; `docs/examples/models-moe.yaml` shows the entry. Pick a GGUF
  (needs a model and license choice), add it and tune it with `bench`.
  Deferred again in Phase 6 (2026-12-19).
- **Named connectors (2026-12-21).** Cline, Zed, Aider and JetBrains connectors are built
  only for programs the user actually runs; their config formats are unverified. The
  generic `crisol connect env` covers any other client (see Done).
  Roo Code is skipped (its repository is archived, `docs/research/phase-5-editor-integration.md`).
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

## Decided and closed (user, 2026-12-21)

- A two-level model/preset dropdown in the editor: dropped (owner, 2026-12-22). A preset change reloads the model anyway, so it is not a UI choice.
- Q4_K_M as first-run default: not now; the Q8_0 works and is measured, the saving is under 1 GB.
- Per-call timeouts: left at 5 s (lists) and 60 s (unload); measured 0.5 s and 0.14 s, so they cost nothing.
- Reasoning text in history: stays out of later turns (ADR-0021); no quality problem shows otherwise.
- Orphaned-GPU check telling llama-swap instances apart: dropped; it only matters with two stacks.
- `model apply` outside Compose: dropped; it already says "NOT validated" and the setup is Compose.
- Energy of short requests: keep the warning, do not drop short runs from the median.

## Done

- `doctor` warns about a `#` line inside a `cmd` or macro block of the llama-swap
  config (v0.9.1).
- Generic `crisol connect env` (built, v0.9.1): prints the base URL, a key
  placeholder, the default model and the model ids as environment variables
  for any OpenAI-compatible client.
- Endpoint contract written, `docs/endpoint-contract.md` (v0.9.1).
- BFCL scoring accepts a nested object as an answer value and a function with
  no parameters (v0.9.1).
- `Experiment.baseline` loads from the experiment file (v0.9.1).
- Phase 9, consolidation review (v0.9.0): the KV bytes-per-element table is
  one table in `domain/kv_cache.py`; unit tests no longer read `CRISOL_*`
  variables from the shell; the process-kill test checks the grandchild.
- Phase 10, performance measurement (v0.8.0): `crisol perf run|report|compare|
  profile` and `make perf-tooling`; first baseline in `docs/perf-baseline.md`.
- Phase 7: `crisol tune run` runs the worst corner first (`run_feasibility`).
- `bench` records the think switch in its CSV (`think` column).
- Tool-call support in `LLMProvider` (Phase 6 Step 2: `ChatRequest.tools`,
  `ToolCall`); a Crisol tool loop is not built (ADR-0031).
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

## Speed-up candidates from the Phase 10 baseline

Done in v0.8.1: the tune-flow test (10.1 s to 0.46 s, it no longer really sleeps) and the
start-up lazy import (`cli.help` 0.51 s to 0.26 s, `cli.version` 0.44 s to 0.20 s). The
remaining start-up (about 0.2 s) is typer, rich and click themselves. Checked 2026-12-21: no test
really sleeps any more (the slowest takes 1.0 s, the suite 23 s), so a fake clock
is not needed. Measure with `crisol perf profile tests` and
compare with `crisol perf compare`.
