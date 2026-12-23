# Backlog

Ideas that were deferred, each with one line saying why. Nothing here is
scheduled. Move an item into a phase in `docs/plan.md` when it is picked up.

## Consolidation phase after Phase 14 (owner idea, 2026-12-22)

**Status (2026-12-23):** Phase 15 built the docs-freshness tests
(`tests/unit/test_docs_freshness.py`) and ran `docs-auditor` at every checkpoint.
Still open: group the CHANGELOG by phase, the `crisol perf compare` against the
baseline on the `stack` group (needs a GPU window), and the owner's README review
and quiz. The text below is the original idea.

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
- **Tidy:** group the CHANGELOG entries by phase; check the old backlog
  items against the code; remove dead code and unused fixtures; look at
  mutation survivors left over.
- **The README review is the owner's job (owner, 2026-12-22).** He is the main
  reviewer of the README and must stay so. The coordinator and the agents may
  help him edit it and may review small changes he asks about, but they never
  take the review over, never present the README as reviewed on their own, and
  never ask him to hand it over. The README is not changed or merged without
  his say.
- **Then the README review and the quiz** (owner), with the quiz questions in
  `docs/research/quiz-questions.md`.

## Clearer commands in the README usage table (owner, 2026-12-22): done

The owner is not fully convinced by how the commands are presented in the
README "Usage" table. Improve it so it is clear how to write each command:
the exact form, which arguments and options are required or optional, one
short example per command, and when to use it. The owner reviews the new
table (he is the main reviewer of the README); agents only help edit.

The table itself shipped in `v0.12.2` (PR #110). Phase 15 is released as `v1.0.0` (owner, 2026-12-22). The owner reviewed the whole README before `v1.0.0` and found it fine (2026-12-22); the last edits (two `bench eval` rows, the test count) shipped in it. A patch release only if a fix is needed.

## Priority after Phase 13 and Phase 14 (owner, 2026-12-22)

**Test what has never run for real (narrowed, owner 2026-12-22).** The wide
pass is dropped as impractical: a gated Hugging Face repo needs the owner's
token, the CPU backend on a machine with no NVIDIA GPU needs hardware he does
not have (the CPU path was measured on this machine), and the retry of a failed
`tune` run needs an injected fault (fakes cover the logic). What stays:

- Order (owner): the Open WebUI checks and the full real-path quickstart test
  first, then Phase 15, then a real MoE model, then the tuning extras, then
  `llama-bench` (a cross-check of `crisol perf` speeds against llama.cpp's own
  tool).
- Cheap extras when the GPU window for those checks is open anyway:
  `crisol runtime recover` against a real stack, the perf foreign-GPU baseline
  (limit `min(1000, baseline+300)`), `model pull --force`, and a long
  `crisol chat --model auto` conversation.
- README rendering on GitHub and the GIF pacing (the owner looks).

## Order after `v1.0.0` (owner, 2026-12-22)

One release per item, in this order, from the roadmap in `docs/plan.md`: `v1.0.1` monitor a mutation run, `v1.0.2` measure the execution time of mutation testing, `v1.0.3` speed up mutation runs, `v1.0.4` tests for the survivors in older code, `v1.0.5` the small items found in Phase 15. After that the owner decides about the MoE model and the other kept features (the MoE model was postponed on 2026-12-22).

The first two items, as first written:

1. **Monitor a mutation run.** `make mutate` shows nothing while it runs, so nobody
   can tell whether it is working, how far it is or how long is left. Add a way to
   watch it: how many mutants are done of the total, how many survived so far, the
   current module, the elapsed time and an estimate of the time left. It could be
   a progress line from `mutmut` output, or a small `make mutate-status` that reads
   the `mutants/` folder of a run in progress. It must not change what the run
   measures.
2. **Speed up mutation testing, after item 1.** A run on the changed modules of one
   checkpoint takes tens of minutes and holds back reviews. Measure first (time per
   mutant, which tests each mutant runs), then try: run only the tests that cover
   the mutated module, split the module list across parallel runs, skip mutants in
   code that is only message text, and stop a mutant at its first failing test. Keep
   what works, and say what each change saves in minutes.

## Priority (owner, 2026-12-22)

- **Gated and custom-licence models from a second provider (owner, 2026-12-23: not now).**
  The second-provider work covers open models only. Gated models need an account and the
  platform's terms read first (`docs/research/second-gguf-provider.md`, question 7).
- **Another provider of GGUF files (high priority, owner, 2026-12-23).** Today the
  downloads come only from Hugging Face (`infrastructure/modelstore/hub_store.py`
  and `http_store.py`). Add a second provider, preferably a service hosted and
  controlled in China (for example ModelScope, which also hosts GGUF files), so a
  download does not depend on one host. To decide: the provider list and which
  works without an account; how the model registry names a repo and a file per
  provider; sha256 and revision checks must stay the same; a fallback order or a
  `--provider` choice; the licence of each model stays visible before a
  download; check what the service's terms and mirrors require. Needs a port
  decision (the model store port already exists) and an ADR if the registry
  format changes. Do not download models until the owner gives a window.
- **Full real-path quickstart test, done (2026-12-22, on the owner's PC,
  isolated compose project and home).** Passed: fresh `gh repo clone` and
  `git pull`, `install.sh`, `quickstart.sh` with the real download prompt, the
  1.8 GB download (76 s, 24 MB/s) and its sha256 check, `compose up`, doctor,
  a chat on the GPU (model on the GPU in about 3 s, 116 tok/s), a chat through
  Open WebUI, `crisol ui stop` and `start` (only Open WebUI is removed; llama-swap
  and the data volume stay; login works after start). The real stack was down
  10.5 minutes and came back healthy. Not verified: a first-time image pull,
  the ttl (900 s) expiring (the model was still loaded after 8 minutes; the
  agent unloaded it by hand), and whether Open WebUI background tasks keep it
  alive (they are switched off in compose; a browser would be needed). The small
  fixes it found were made in PR #100.

The README rework and the license were done in v0.9.4 and v0.9.5.

## Other items

- **Windows/macOS deploy artifacts.** The single target machine is Linux.
- **llama-server router mode instead of llama-swap.** Revisit when idle
  processes fully release the GPU.
- **Automatic flag sweeps / auto-tune.** Done as designed experiments in
  Phase 7 (`crisol tune`, ADR-0035); a search that needs no person (random or
  Bayesian) stays out.
- **AMD/Intel GPU detection.** No such hardware yet.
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
- **Before Phase 15, housekeeping (owner, 2026-12-22): Open WebUI follow-ups.** Measure whether the background-task switches let
  the ttl expire (`nvidia-smi` after a chat). `crisol ui stop` was checked
  on 2026-12-22 (see "Full real-path quickstart test" below).
- **Reflection loop (dropped) and `crisol server` (deferred).** Plan Phase 2
  (commits 28-40) is dropped (ADR-0034, 2026-12-19): it offers no benefit for
  us. The server (42-46) has nothing left to serve (ADR-0022); the idea is
  folded into "Remote / client-server access" below (owner, 2026-12-22). `fastapi` and `uvicorn` were dropped in Phase 9; the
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
- **Quality evals (cut from Phase 6, 2026-12-19).** lm-evaluation-harness
  (`api` extra, separate environment; optional external cross-check),
  perplexity and KL divergence (they do not rank different models). Pointers:
  `docs/research/tuning-and-benchmarks.md` sections 5.2-5.4 and
  `docs/research/phase-6-benchmarks.md`.
- **`llama-bench` as a manual cross-check.** Run by hand to compare with
  `crisol bench`; never in tests, because it bypasses llama-swap and presets.
- **An authored tool or format test set: dropped (owner, 2026-12-23).** It was only
  a fallback if Step 2 of Phase 6 could not copy public items; it could.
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
  generic `crisol connect env` covers any other client (see Done). No
  separate "other editor clients" item (owner, 2026-12-22).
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

## Later, low priority, kept (owner, 2026-12-22)

- **Quality evals:** lm-evaluation-harness, perplexity and KL divergence (see
  "Quality evals" above).
- **Windows/macOS deploy files, AMD/Intel GPU detection, multi-GPU support and
  remote / client-server access** (see "Other items"). The `crisol server`
  command belongs to the last one.

## Goes to another project (owner, 2026-12-22)

Not Crisol work; kept as notes so the idea is not lost.

- **Pixel-level desktop automation:** a model that controls the PC by looking
  at screenshots and moving the mouse, instead of reading page structure.
  Belongs with the agent project below (ADR-0031).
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

## Decided and closed (user, 2026-12-21)

- A two-level model/preset dropdown in the editor: dropped (owner, 2026-12-22). A preset change reloads the model anyway, so it is not a UI choice.
- Q4_K_M as first-run default: not now; the Q8_0 works and is measured, the saving is under 1 GB.
- Per-call timeouts: left at 5 s (lists) and 60 s (unload); measured 0.5 s and 0.14 s, so they cost nothing.
- Reasoning text in history: stays out of later turns (ADR-0021); no quality problem shows otherwise.
- Orphaned-GPU check telling llama-swap instances apart: dropped; it only matters with two stacks.
- `model apply` outside Compose: dropped; it already says "NOT validated" and the setup is Compose.
- Energy of short requests: keep the warning, do not drop short runs from the median.

## Found during Phase 15 (2026-12-22)

- **Continue agent edits (cause found):** with thinking on, a whole-file edit of 30
  functions was cut at `max_tokens` 4096 (`finish_reason` length, 16 of 30 functions);
  at 8192 it finished (5797 tokens), and with `/no_think` it finished at 2309 tokens.
  Continue's default `maxTokens` is 4096, so a long answer is cut. Workaround: set
  `maxTokens: 8192` in the Continue model options. The owner decided not to change
  `crisol connect continue` for this (2026-12-22).
- **Short ttl:** a model with a short ttl unloads as set, and a live test of it must not
  wait 15 minutes: use `make live-ttl` with a 5 s ttl.
- **`crisol perf run` and the stack group:** a plain `perf run` leaves out the `stack`
  group on purpose (it needs the stack up and a free GPU, and it unloads the loaded
  models); `--group stack` runs it (`docs/runtime.md`). Open question for the owner:
  keep it so, or add an `--all` flag. The stack baseline is not measured yet (needs a
  GPU window).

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
- Phase 10 speed-ups (v0.8.1): the tune-flow test went from 10.1 s to 0.46 s
  (it no longer really sleeps) and the start-up lazy import cut `cli.help`
  from 0.51 s to 0.26 s and `cli.version` from 0.44 s to 0.20 s. The rest of
  the start-up (about 0.2 s) is typer, rich and click. No test really sleeps
  any more (checked 2026-12-21: slowest 1.0 s, suite 23 s). Measure with
  `crisol perf profile tests` and `crisol perf compare`.
- Phase 12, model router (v0.10.0): `--model auto`, `crisol model route`.
- Phase 14, faster evals (v0.11.0): `--quick`, `--against`, reuse of stored
  results, a stated margin; replaces the old "faster, shorter evals" item.
- Phase 13, CPU backend and light model (v0.12.0): `backend: cpu`, the
  0.8B example; replaces the old priority 1 and 2 items (run on the CPU, pick
  a light model). The light model stays an example, not shipped.
- Router signals `prompt_contains` and `has_tools` (PR #93). Still to do:
  measure a real rule set on the quick sample.
- Licence notice before `crisol model pull` (PR #94, ADR-0041).
- Quickstart clean-container test (2026-12-22, all 9 steps passed) and its
  rough edges (PR #89); the small fixes of the real-path test (PR #100).
- ADR statuses: all 34 are Accepted.
- Live check of `ttl: 0` and "/" in ids, and of the Open WebUI picker
  (PR #96).
