# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `make test-changes` (`scripts/check_test_changes.py`, standard library
  only) fails a branch that removes a test function or adds a skip or xfail,
  unless a commit that touched the file has a `Test-change: <reason>` git
  trailer. CI runs it on every pull request.

## [1.1.1] - 2026-12-23

### Fixed

- The `http` downloader answers a 416 for a part file's offset by deleting the
  part file and asking once more from zero, like the ModelScope one; a second
  416 is an error.
- A download is reported done only after its SHA-256 has been checked and the
  file has its final name, in all three downloaders (before, the last
  progress line could say done for a file that then failed the check).
- `Content-Range` is matched without regard to case (`Bytes 10-99/100`).
- A `sha256` written as a YAML number in `config/models.yaml` gives an error
  that says to quote it; `crisol model add|set|pin` always write the pin in
  double quotes, so a pin of digits only cannot turn into a number.
- `model_download: hub`: the progress loop could report no progress when the
  download finished before its first check (a flaky contract test showed it);
  it now always reports.
- `hf_base_url` with a port that is not a number (`https://huggingface.co:bad`)
  is a configuration error at load time instead of a raw httpx error later.
- A 3xx reply with no `Location` header (300, 304, ...) is a source error in
  the `http`, ModelScope and `hub` downloaders instead of a raw `KeyError`.

### Security

- The `http` downloader and the `hub` downloader's ranged read follow
  redirects by hand and refuse any hop that is not https (http to this machine
  is still allowed), like the ModelScope one; a redirect to another origin does not carry the Hugging Face token. A redirect chain is cut at 10
  hops.
- `model_download: hub` sends the Hugging Face token only when the endpoint
  the library actually uses (`HF_ENDPOINT`, which `huggingface_hub` reads once
  when it is imported) is https on huggingface.co or a subdomain; with another
  endpoint no token is passed.
- `model_download: hub` passes `token=False` to the library for an endpoint
  that is not https Hugging Face; before it passed None, which the library
  reads as "use `HF_TOKEN` or the cached login", so a custom endpoint could
  still receive the ambient token. This affected only a setup with
  `model_download: hub`, `HF_ENDPOINT` set to a host other than Hugging Face and
  a token in `HF_TOKEN` or a cached login; if you ran that way, rotate the
  token.
- The first URL of an `http` or ModelScope download must be https (http only
  for localhost, 127.0.0.1 or ::1), and a redirect hop may use http only when
  that first URL was itself local; a remote URL redirecting to this machine is
  refused.
- `ModelScopeModelStore` refuses a base URL that is not https (http only for
  localhost, 127.0.0.1 or ::1).

## [1.1.0] - 2026-12-22

### Added

- A `source:` in `config/models.yaml` may pin a `sha256` and list `mirrors:`
  for another provider (`modelscope: {repo, revision}`). Both are optional
  (ADR-0043).
- ModelScope as a second provider of GGUF files, over plain HTTPS with no new
  dependency: `crisol model pull --provider modelscope`, or the
  `model_provider` setting. The choice is explicit; there is no fallback. A
  pull from ModelScope shows the licence of both cards and warns when they
  differ. A pinned `sha256` makes every store refuse a server that declares
  another digest, before any byte is fetched. `hf_base_url` points the HTTP
  downloader at a Hugging Face compatible mirror such as hf-mirror.
- `crisol model add|set --sha256` pins the digest of a source, and
  `crisol model pin <id>` asks the provider for it and writes it into
  `config/models.yaml`. A new repository or file on a pinned source needs a
  new `--sha256`.
- `crisol model pin <id> --force` replaces a pin that differs from the digest
  the provider declares; without it the command refuses and shows both.
- A pull from a provider other than Hugging Face warns, before the download,
  when the source has no `mirrors:` entry and no `sha256`: the mirror repo is
  guessed from the repo name, so pin it.
- `./quickstart.sh --mirror` downloads the default model from ModelScope
  (off by default); the script's pinned sha256 still decides.

### Security

- `hf_base_url` must be https (http only for localhost, 127.0.0.1 or ::1), and
  the Hugging Face token is sent only to huggingface.co and its subdomains.
- ModelScope downloads refuse a redirect to plain http, and `quickstart.sh`
  asks curl for https only. A 206 reply that does not start at the requested
  byte is refused.
- The Hugging Face downloader refuses a 206 whose `Content-Range` does not
  start at the requested byte, or has none, like the ModelScope one.

## [1.0.6] - 2026-12-22

The repository is public. No change in the Crisol commands.

### Added

- A `Security` workflow, called first by CI on every pull request and push to
  `main` (documentation-only ones included) and run weekly: gitleaks over the
  full history, detect-secrets over the tracked files and zizmor over the
  workflows. The CI `check` job starts only when it passes. An `Audit`
  workflow runs pip-audit over the locked dependencies in parallel and does
  not block `check`. `make secrets` runs the secret scans locally;
  `docs/security.md` explains the checks.

### Changed

- CI runs on every pull request. A pull request that changes only `*.md` files
  skips the slow steps, so the required `check` job still reports in seconds.
- CI: read-only `contents` permission, actions pinned to commit SHAs and
  checkout no longer persists credentials. Added `SECURITY.md`,
  `CONTRIBUTING.md`, `.github/CODEOWNERS` and weekly Dependabot updates for
  GitHub Actions. The fake home path in two editor tests is neutral and a
  research note no longer names a local folder.
- Repository settings (not files): rulesets on `main` and on `v*` tags, squash
  merging only, fork pull requests need approval, secret scanning with push
  protection, private vulnerability reporting, CodeQL and Dependabot alerts.

## [1.0.5] - 2026-12-22

### Changed

- `crisol bench eval runs` keeps the run id on one line in a narrow terminal, so
  it can be copied whole.
- One `ID_SEPARATOR` constant in `domain/model_ids.py`; the duplicate
  `PRESET_SEPARATOR` is gone. No change in behavior.
- `docs/runtime.md` says how to run `crisol tune run` against the real stack
  (`CRISOL_LLAMA_SWAP_CONFIG`).

## [1.0.4] - 2026-12-22

### Changed

- Tests for the mutation survivors in older code: `bench_eval.py` (57 to 2),
  `evals/compare.py` and `bench/runner.py` (15 to 8), the bench report and
  model CLIs (53 to 3) and `chat.py` and `model.py` (38 to 8). The survivors
  left are equivalent mutants, listed in the commit messages. No code under
  `src/` changed and no bug was found.

## [1.0.3] - 2026-12-22

### Changed

- `make mutate` is about 50 percent faster on the two-module benchmark (about
  60 s to about 28 s, same survivors). The stats run uses 6 pytest-xdist
  workers (installed only in the throwaway mutmut environment), and
  `scripts/mutate_run.py` limits mutant generation to the `FILES` you give
  instead of generating mutants for all of `src/`. With other `FILES` in the
  same `mutants/` folder the old results stay listed but their mutated code is
  replaced; delete `mutants/` between sets of files. Measurements in
  `docs/research/mutation-timing.md`.
- `scripts/mutate_run.py` refuses a `FILES` entry that does not start with
  `src/` and end with `.py`, with a clear message, instead of mutating
  nothing. `make mutate-progress` runs `make mutate` per module, so
  `mutants/` ends up holding the last module's mutated code only; with more
  than one module it now prints a note saying so.

## [1.0.2] - 2026-12-22

### Added

- `make mutate-times` shows where the time of a `make mutate` run went, from
  the `mutants/` folder: per module the mutants, seconds, mean per mutant and
  slowest mutant; for the run the stats phase, the tests that cover each
  mutated function, the time spent in killed, survived and timed-out mutants
  and the five slowest mutants. `ARGS="--csv <path>"` appends one row per
  module to a CSV file to compare runs. It only reads the folder, so it does
  not change what the run measures (`scripts/mutate_times.py`, standard
  library only).

## [1.0.1] - 2026-12-22

### Added

- `make mutate-status` and `make mutate-watch` show how far a `make mutate`
  run has got, from a second terminal: mutants done of total, killed,
  survived, timed out and suspicious counts, the module being worked on, the
  elapsed time and an estimate of the time left. `mutate-watch` prints again
  every 10 seconds until the run ends. They only read the `mutants/` folder
  (`scripts/mutate_status.py`, standard library only), so they do not change
  what the run measures; `make mutate` itself is unchanged.

## [1.0.0] - 2026-12-22

The first release of the project.

Crisol runs language models on your own computer, on top of llama.cpp and
llama-swap. You chat with them in the terminal, in Open WebUI or in VS Code.
Crisol measures speed, GPU memory and answer quality, and tunes model presets
with small experiments.

Phase 15 is the consolidation. It adds no feature: shared helpers in the
command line, two long modules split, tests and docs checked by tools, the CI
hardened, the `psutil` dependency removed, `crisol bench eval runs` and
`remove-run` added, and more than 5,700 fast tests.

### Added

- `crisol bench eval runs` lists the runs in the eval CSV (id, rows, models,
  suites, mode, date), and `crisol bench eval remove-run <run_id>` removes
  every row of one run after showing what it holds and asking (`--yes` skips
  the question). The other rows are kept byte for byte and the file is
  replaced atomically, so nobody has to edit the CSV by hand.

### Changed

- The `huggingface-hub` pin is written once (the `hf` extra); the dev group uses the
  extra instead of repeating it. No change for users.
- Shared command-line helpers (`say`, `ask_user`, `fail`) live in one module.
- `bench_eval` and `model` are split into smaller modules, and the model id
  is split and joined in one place (`domain/model_ids.py`).
- Tests check that the docs match the code (counts, ADR index, supported
  commands).
- CI runs with a read-only token and a timeout, and it cancels superseded runs
  of a pull request only.
- The README usage table is grouped by task.

### Removed

- The `psutil` dependency (ADR-0042). Total RAM is read from `/proc/meminfo`, with the
  same value on Linux and 0 MiB where the file does not exist.

### Implemented phases, in order

1. Phase 0, `v0.1.0`: the skeleton, with the project setup, CI, import rules
   and the first decision records.
2. Phase 1, `v0.2.0`: chat, `doctor` and `bench` on a llama-swap runtime.
3. Phase 3, `v0.3.0`: Open WebUI running on top of llama-swap.
4. Phase 4, `v0.4.0`: model management: pull, list, add, set, remove and show.
5. Phase 5, `v0.5.0`: `crisol connect`, which connects the local models to
   VS Code through Continue and Copilot Chat.
6. Phase 6, `v0.6.0`: benchmarks, with speed and memory in `bench` and answer
   quality in `bench eval`.
7. Phase 7, `v0.7.0`: `crisol tune`, which tunes a model with designed
   experiments.
8. Phase 10, `v0.8.0`: `crisol perf`, which times Crisol's own commands, with
   a stored baseline.
9. Phase 9, `v0.9.0`: a read-only consolidation review, followed by small
   cleanups.
10. Phase 12, `v0.10.0`: the model router, a rule that picks the model for a
    request.
11. Phase 14, `v0.11.0`: faster, shorter evals, with a quick sample mode.
12. Phase 13, `v0.12.0`: the CPU backend, so Crisol runs without a GPU.
13. Phase 15, `v1.0.0`: the consolidation above.

### Upcoming phases

- Phase 8, remote access: a client-server mode with API keys. Deferred, low
  priority.
- Phase 11, long GPU runs: long measurement runs on a separate computer. A
  placeholder.
- After 1.0.0, a patch for any README fixes.

### Dropped phases

- Phase 2, the reflection loop: dropped on 2026-12-19 because it offered no
  benefit for this project (ADR-0034).
- Phase 5b, tools and MCP: moved out of Crisol on 2026-12-21. It may become a
  separate project.

### Small changes outside a phase

- 0.3.1: Open WebUI listens on port 3001.
- 0.3.2: a live smoke test for Open WebUI, and a research report on tuning.
- 0.4.1: `crisol ui` waits until Open WebUI is up.
- 0.5.1: the `:agent` preset has the right size, 40960 tokens.
- 0.6.1: `crisol bench eval` writes to its own results file.
- 0.7.1: spikes that checked the KV-cache formula and the machine's noise.
- 0.8.1: faster start-up and a faster test suite.
- 0.12.1: the licence is shown before a model download, and two new router
  signals. Also `make live-ttl`, and small fixes to `doctor` and `install.sh`.
- 0.12.2: the README usage table is grouped by task.

## [0.12.2] - 2026-12-22

### Changed

- README "Usage" is clearer: commands are grouped by task, each with its exact
  form, a legend for required and optional parts, one example and when to use
  it. It also fixes the wrong `eval report` and `eval compare` names, which are
  `bench eval report` and `bench eval compare`. No code change.

## [0.12.1] - 2026-12-22

### Added

- Router signals (ADR-0038): `prompt_contains` (a case-insensitive substring
  of the last user message; a list, blank entries refused) and `has_tools`
  (`true` or `false`; chat sends no tools, so only `has_tools: false` matches
  there). `crisol model route --tools` tries a request with tools.
- `crisol model pull` shows the licence from the model card before it
  downloads and asks to continue (`--yes` skips the question). Apache-2.0 and
  MIT count as checked; any other licence gets a plain warning that it is the
  user's responsibility, and an unreadable card says "licence unknown". The
  `ModelStore` port gains `licence(source)` (ADR-0041).
- `make live-ttl MODEL=<gguf> [BACKEND=cpu]`: an opt-in live check that a
  model unloads after a 5 s ttl, in about a minute (`docs/runtime.md`).

### Changed

- The doctor hint for a missing model file says the model is optional until
  it is used and names `crisol model pull <id>` to fetch it.
- `quickstart.sh` runs its first chat with `--no-think`, so the reply is short.
- The README opens with what Crisol is, does and is for, names a capability
  in each feature heading, and explains the architecture; `docs/install.md`
  describes the `install.sh` and `quickstart.sh` flow and records the real-path
  test on a GPU machine (2026-12-22) and the clean-container test as passed.
- Internal clean-up from the Phase 15 review, no change of behavior: one
  `RunMode` enum for the eval run modes, one `is_count` and one CSV cell helper,
  and a few duplicate helpers removed.

### Fixed

- `crisol doctor` on `backend: cpu` now gives the CPU compose command in the
  hint of the "Default model configured" check, as it already did for "Server
  reachable". It named the CUDA compose file before.
- The tuning checks and the KV estimate read `--flag=value` as they read
  `--flag value`; before, a flag written with `=` was read as not set.
- `install.sh` names git's error line (the first line starting with `fatal:`
  or `error:`, else the first line, else `no message`) when `git pull` fails,
  in the Skipped list. The pull output is now shown after the pull ends, not
  live.
- `quickstart.sh` waits up to 60 s (`CRISOL_WAIT_SECONDS`, each poll limited to
  2 s) for Open WebUI to answer before it runs `crisol doctor`, so doctor no
  longer warns that the UI does not answer right after `docker compose up -d`.
- `install.sh` on a re-run lists `uv sync --locked` under Skipped when the
  environment is already in sync, instead of under Done.
- `crisol --version` prints the same as `crisol version`.
- `crisol bench eval --against` also requires the reference to have run on the
  same server build as the current run. A different build, or an unknown build
  on either side, is refused after the build probe and before any item, with a
  one-line message naming both builds and saying to run the reference again.

## [0.12.0] - 2026-12-21

Phase 13, the CPU backend (ADR-0039), an opt-in; the default is unchanged.

### Added

- The CPU install path is documented in `docs/install.md`, `docs/runtime.md`
  and the README: the default stays the fake provider, the CPU backend is
  opt-in, with the light model Qwen3.5-0.8B (about 41 tokens per second on an
  i7-8700) and the quick-sample numbers with their caveats.
- With `backend: cpu`, `crisol doctor` checks that `LLAMA_SWAP_CPU_TAG` is a
  pinned CPU tag, prints the `compose.cpu.yaml` start command when the server
  is down, and skips the GPU residency check (the CPU backend uses no GPU).
- `crisol perf` on a machine with no GPU (the CPU backend) reports the
  `stack.vram` probe as refused ("no GPU found") instead of an empty row.
- With `backend: cpu`, `crisol tune` runs with no GPU sensor: the GPU
  responses are left out of the results, and an experiment that sets a GPU
  flag (layers, `--flash-attn`, KV cache type) or optimizes or limits a GPU
  response is refused with a one-line reason.
- With `backend: cpu` the hardware detector never runs `nvidia-smi`: the
  profile has no GPU and the system RAM, which is a normal result.
- With `backend: cpu`, `crisol model apply` writes CPU runner flags into the
  llama-swap config: `--n-gpu-layers 0`, an explicit `--threads`, and no
  `--flash-attn` or `--cache-type-*` (also the short `-fa`, `-ctk`, `-ctv`
  and the `--flag=value` spelling). The CUDA output is unchanged.
- `deploy/runtime/compose.cpu.yaml` starts the llama-swap CPU image
  (`LLAMA_SWAP_CPU_TAG` in `.env`) with no NVIDIA device, for `backend: cpu`.
- New `backend` setting (`cuda` by default, or `cpu`) for the llama-swap
  runtime; any other value is a config error. The default is unchanged.

### Fixed

- On the CPU backend, `crisol doctor` no longer accepts a tag such as
  `latest-cpu` as pinned, and `crisol model apply` keeps a quoted flag value
  as one argument and treats `-ngl` as the layers flag.
- `crisol model apply` on the CPU backend also zeroes the layers flag written
  as `--n-gpu-layers=99` or `-ngl=99`, instead of adding a second flag.
- `crisol tune` on the CPU backend also refuses a factor that sets a GPU flag
  in its short spelling (`-fa`, `-ctk`, `-ctv`) or as `--flag=value`.
- `crisol model pull` with `backend: cpu` checks the model against the
  system RAM (no CUDA overhead) and its messages say RAM, not VRAM. The
  budget is 80 percent of the total RAM, so the system keeps some; `--vram`
  then stands for the total RAM.
- `crisol runtime status` with `backend: cpu` prints a `System RAM` line
  instead of the GPU memory line.

## [0.11.0] - 2026-12-21

Phase 14, faster and shorter evals (ADR-0040).

Measured on one PC (8 GB card): a quick run takes about a third of the full
time (8B: 340 of 967 s) and a rerun with reuse takes seconds. The full score
of every model and suite cell lies inside the quick 95 percent range and the
model order agrees, but quick cannot separate close models. The router eval
of `auto` (quick sample): 68 of 80 items against 65 of 80 for always-1.7B,
28 of 80 sent to the 8B; the pass mark is met but thin, so routing stays a
commented-out example.

### Added

- `crisol bench eval` copies the stored result of an item whose model, preset,
  thinking switch, server build, id and prompt are unchanged instead of
  requesting it, in full runs too, and prints `reused N of M`; `--fresh` turns
  it off (needed after replacing the weights under the same model id).
- `eval.csv` has two more columns, `item_hash` (prompt, tools and answer
  budget) and `mode` (`quick` or `full`); older files migrate when next
  appended to and their rows read as empty. `eval report` shows the mode and
  no longer lets a quick run hide a full one; `eval compare` names the mode of
  each side and notes a quick-against-full pair.
- `crisol bench eval --against MODEL` stops a suite as soon as the count of
  passes decides it against the stored score of a reference model on the
  same items ("worse than the reference" or "at least as good on this
  sample"); no stored rows of the reference is an error.
- A suite that `--against` ended early is written with the run mode
  `quick-stopped`: `eval report` and `eval compare` show it as its own row,
  never as the quick score of that model, and it is never used as a
  reference. The margin line says "stopped early at n=12 of 97" and the
  `reused N of M` line counts the items the run was meant to do.
- `--against` only uses a reference with the same items and answer budget:
  the stored rows must carry the item hash of this run (same prompt, tools,
  scoring inputs and budget) and the same run mode, quick or full; otherwise
  the command exits with a one-line error asking for a reference run with
  `--quick`. The item hash now also covers what scores the item, so
  correcting an items file stops the reuse of its old rows; rows written
  before keep their old hashes and never match.
- `crisol bench eval` prints, after each suite, a margin line: the number of
  items run out of the suite ("sample" when it is not all of it), the 95
  percent range as plus or minus points, and how many replies were cut.
- `crisol bench eval --quick` (with a 512-token answer budget) runs a fixed stratified sample of each suite
  (30 IFEval, 30 GSM8K, 20 BFCL items) with thinking off unless `--think`
  is given, and does not ask the long-run question; not with `--limit`.

## [0.10.0] - 2026-12-21

Phase 12, the model router. The router eval of `auto` was measured later,
with Phase 14 (see 0.11.0).

### Changed

- The README Quickstart is three commands: clone, `./install.sh`,
  `./quickstart.sh`.

### Added

- `./install.sh` installs or updates Crisol in one step: `git pull --ff-only`
  in a clean checkout, `uv sync --locked`, and the settings, `~/models` and
  `deploy/runtime/.env` only when missing. `--dry-run` prints the actions.
  It never uses sudo.
- `./quickstart.sh` runs the first chat: it starts the server, runs
  `crisol doctor` and `crisol chat "hello"`. It asks before the 1.8 GB model
  download (`--yes` skips the question; `--dry-run` prints the commands) and
  falls back to the fake provider when there is no GPU or Docker. When the
  model exists but the llama-swap or Open WebUI image is missing locally, it
  asks before the first pull (several GB) too.

- `config/models.yaml` may have an optional `routing:` block (default model,
  sticky, rules) for the model router; it is read and validated, and used by
  `chat --model auto` and `bench eval -m auto`. Setting `default_model` to `auto` is now an error.
  `config/models.yaml` ships a commented-out example block (switched off,
  so the shipped config has no routing); its dry-run split and the pass mark
  are in `docs/runtime.md`. The router eval is pending (Phase 14).
- `crisol model route "<text>"` shows which model the routing rules would
  pick, with no request and no GPU; `--loaded <alias>` shows the sticky
  choice. `crisol model route --eval` counts, per suite and in total, how
  many of the 187 bundled eval questions go to each model (`--show` lists
  them).
- `crisol chat --model auto` chooses the model for each turn from the
  `routing:` rules, keeping the loaded model when sticky, and prints
  `route: <model> (<reason>)` before the reply. It needs a `routing:` block.
- `crisol bench eval -m auto` lets the routing rules choose the model of
  each eval item (the loaded model is the one that answered the previous
  item). Each item line ends with `-> <model>`; rows are recorded under
  `auto` with the answering model at the start of `detail`, so
  `bench eval compare` works as before. Needs a `routing:` block.

### Fixed

- The model router's `prompt_chars_over` and `prompt_chars_under` rules now
  measure the whole request (all messages), not only the last user message.
  The code-fence rule still checks the last user message.
- `crisol model route --loaded <alias>` now fails with a one-line error
  naming the known aliases when the alias is not registered.
- A model alias named `auto` in the models file is now an error, because
  `--model auto` means the router.
- A `routing:` rule that sets both `prompt_chars_over` and
  `prompt_chars_under` with over not below under can never match; the
  models file now fails with a message naming both values.


## [0.9.6] - 2026-12-21

### Changed

- The README no longer has a Status section.

### Added

- `crisol tune` retries a run once when the server was unreachable or
  answered 502, 503 or 504. Only the last attempt is recorded; a success
  after a retry is marked "retried once after: ..." in `runs.csv`. Other
  failures are not retried.
- `crisol perf` stops a sitting when other programs grab GPU memory after it
  starts. The first foreign-memory reading within the limit of the sitting
  is kept; a later GPU probe is refused when other programs hold more than
  that reading plus 300 MiB (the tuning default), and the 1000 MiB ceiling
  still applies, so the rule can only get stricter. The refusal says how
  much memory other programs hold now, the reading at the start and the
  limit. Tuning is unchanged.
- `crisol doctor` has a check, "No unlisted models", that warns when a
  model in the llama-swap config sets `unlisted: true`: llama-swap v280
  hides it from `/v1/models` but `/running` still lists it.
- `crisol runtime recover [--yes]` frees a GPU that stays held: it asks,
  unloads every model and recreates the llama-swap container (the command the
  orphaned-GPU hint printed). Without a terminal it refuses unless `--yes` is
  given. The `doctor` orphaned-GPU hint now names it.
- `crisol tune run` prints, after the block summary, one line per response
  with the main effects and the effect bar of the runs recorded so far (the
  numbers of `tune report`), or says why they are not available yet.
  `tune noise` already prints its estimates (mean, sd, smallest visible
  effect).

### Fixed

- Hardware detection no longer drops the GPU when `nvidia-smi
  --query-compute-apps` fails: the query is retried once, and if it still
  fails the GPU is kept with its compute processes marked unknown
  (`GpuInfo.compute_known`).
- `crisol doctor` no longer reports a false "no orphaned GPU process" when
  the compute processes are unknown: it warns that it could not tell and
  points to `crisol runtime unload --all` or a container restart.

## [0.9.5] - 2026-12-21

Documentation and images only: no behavior change.

### Added

- The animated title banner and six feature GIFs (`docs/img/`), a "Features"
  section in the README, a README rewritten for first-time readers (why,
  engineering, status), `docs/scope.md` (moved from the README),
  `docs/licenses.md` and `docs/gif-guidelines.md`.

## [0.9.4] - 2026-12-21

### Added

- The Apache License 2.0 (`LICENSE`), a note in `NOTICE`, and the license
  fields in `pyproject.toml`.
- `docs/status.md` (what was checked by hand and what is not verified) and
  `docs/install.md` (the full install and quickstart steps).

### Changed

- The README is a front page (370 to about 140 lines); the detail moved to
  `docs/install.md` and `docs/status.md`, nothing was deleted.

## [0.9.3] - 2026-12-21

Tests and backlog cleanup only; no behavior change.

### Tests

- Tests for the mutation survivors of `llamaswap/runtime.py` (20 to 5) and
  `modelstore/http_store.py` (52 to 15); the rest change nothing observable.

## [0.9.2] - 2026-12-21

Documentation and version only: the full thinking-on eval of the `agent`
preset of `qwen3-1.7b-q8_0` (187 items) gave the same scores as the base
model (IFEval 66/97, GSM8K 44/50, BFCL 38/40). Numbers in `docs/runtime.md`.
The 8B full run stays open in the backlog.

## [0.9.1] - 2026-12-21

The no-GPU backlog batch: safe write (B), BFCL (H), baseline (E), doctor (D),
connect env (F) and the endpoint contract (G).

### Added

- `docs/endpoint-contract.md`: what other tools can rely on at
  `http://127.0.0.1:8080/v1` (paths, model ids and presets, streaming,
  thinking, tool calls, key, timeouts, and what is not guaranteed).
- `crisol connect env` prints `export OPENAI_BASE_URL`, `OPENAI_API_KEY` (the
  placeholder `unused`) and `OPENAI_MODEL`, plus the model ids as comments,
  for any OpenAI-compatible client.
- The experiment file takes an optional `baseline` section (`flags` and
  `context_length`), so the settings that runs are compared against can be
  chosen instead of the model's current ones. Unknown keys and bad values
  are refused with the place named.
- `crisol doctor` warns about a line starting with `#` inside a `cmd` or
  macro block of the llama-swap config.

### Changed

- BFCL items can accept a nested object as an answer value
  (`AnswerObject`, compared by keys and standardized values, key order
  ignored). No shipped item changes.
- BFCL scoring accepts a function that declares no `parameters` key (it
  raised `KeyError`); a function with no parameters is now tested.

### Fixed

- BFCL scoring: a returned list shaped like `["object", [["a", 1]]]` no longer
  scores as correct against an accepted object `{"a": 1}` (objects are tagged
  with a marker no JSON value can equal).
- `connect --write`: a target file deleted while the check runs is now refused
  with "changed while writing; run again" instead of a raw "No such file"
  error; no temp file or backup is left.
- BFCL scoring reads an empty or blank arguments text as no arguments (`{}`)
  instead of failing it as invalid JSON.

## [0.9.0] - 2026-12-20

### Performance

Interleaved old/new runs, 15 each, medians, v0.8.1 (tree 9eb0cc2) against
Phase 9, on a machine under background load:

- `crisol --version`: 0.256 s to 0.259 s (same).
- `crisol --help`: 0.266 s to 0.272 s (same).
- `crisol perf --help`: 0.477 s to 0.422 s (12% faster).
- `crisol model --help`: 0.481 s to 0.415 s (14% faster).
- `crisol runtime --help`: 0.472 s to 0.363 s (23% faster).
- `import crisol.bootstrap`: 344 ms to 8.6 ms (about 40 times faster,
  measured with `-X importtime`).
- Fast test suite: about 23 s in `make check` (22.9 s at v0.8.1, same
  within noise).

The full numbers are in the PR #48 description.

### Added

- `make review-hints` and `make design-metrics`. The second runs
  `scripts/design_metrics.py` and appends one row per commit to
  `design.csv`.
- A new import-linter contract: `application` and `infrastructure` may
  not import `crisol.config`.

### Changed

- `bootstrap` is a package with a lazy facade (ADR-0037); `domain.models`
  stays off the CLI start-up path.
- An unreadable or non-mapping settings file now raises `ConfigError`
  naming the file.
- `ConfigError` moved to `domain/errors.py`; it is no longer re-exported
  from `crisol.config.settings`.
- One shared YAML reader, `crisol/yaml_file.py`.
- The `pyproject.toml` description matches what the project does now.

### Fixed

- `crisol perf compare`, `report` and `profile` stop with an error that
  lists the candidates when a short sha fits more than one commit, instead
  of mixing the rows of different commits.
- The run notice says "1 probe", not "1 probes".
- `scripts/mutate_progress.py` writes its log in `CRISOL_PERF_DIR` like
  `crisol perf` does.

### Documentation

- `CRISOL_CONFIG` (the settings file to read) is documented in
  `docs/runtime.md`.

### Removed

- The runtime dependencies `fastapi` and `uvicorn` (nothing imported them;
  the server is deferred, ADR-0022), and the dev dependencies `openai` and
  `pytest-cov` (nothing used them; `make review-hints` fetches `coverage`
  itself). Dev `huggingface-hub` stays, because mypy needs it to type the
  Hub adapter. Nine
  packages leave the lock file: `coverage`, `fastapi`, `jiter`, `openai`,
  `opentelemetry-api`, `pytest-cov`, `sniffio`, `starlette`, `uvicorn`
  (four core, five dev).
- Dead code: `ChatSession.reset`, `extract_answer`, `CHECKED_IDS`,
  `THROTTLE_COLUMN`, `SUITE_BFCL`, `tuning/free_vram.py`, the
  `crisol.domain` re-export facade and others.
- `docs/salvage.md` and plan section 1.

### Internal

- CI skips changes that touch only markdown files.
- A shared CSV store.
- `EvalSuite`, `ProbeGroup` and `ProbeStatus` enums.
- The plan went from 2,916 to about 1,150 lines; released phases are
  archived.

## [0.8.1] - 2026-12-20

Cheap time savings found by the Phase 10 baseline. No behavior change.

### Changed

- CLI start-up is faster: each command module loads only when that command
  runs (`src/crisol/entrypoints/cli/lazy.py`). Measured with `crisol perf
  run`: `cli.help` 0.51 s to 0.26 s, `cli.version` 0.44 s to 0.20 s. The
  help text of all 40 command paths is identical.
- The fast test suite is faster: the tune-flow test goes from 10.1 s to
  0.46 s because it no longer really sleeps, and the real timeouts in four
  process-kill tests are shorter. The whole fast suite goes from about 38 s
  to about 25-30 s.

## [0.8.0] - 2026-12-20

Phase 10: where the time and memory go, with numbers. The first baseline is
in `docs/perf-baseline.md`. Nothing was optimized.

### Added

- `crisol perf`: times Crisol's own commands, the stack and the memory it
  uses (`run`, `report`, `compare`, `profile`), keeps the rows in
  `perf.csv` and the slowest functions in `profile.csv` (stdlib `cProfile`,
  with the overhead factor). See `docs/runtime.md`, "Measuring
  performance". With no `--group`, `perf run` times only the probes that
  need neither the stack nor the GPU, and it asks first.
- `perf_dir` setting and `CRISOL_PERF_DIR`: the folder of `perf.csv` and
  `profile.csv` (default `~/.local/share/crisol/perf`).
- `scripts/perf_tooling.py` and `make perf-tooling ARGS=...`: times
  `make check`, one `make mutate`, the fast tests (slowest tests and suite
  total) and the CI jobs into the same CSV; CPU runs are niced and capped at
  10 minutes.
- `scripts/mutate_progress.py` and `make mutate-progress FILES=...`:
  `make mutate` module by module, with a progress line and the time left.

### Fixed

- `crisol perf report` no longer fails when `perf.csv` mixes timestamps with
  and without a UTC offset; a timestamp without one is read as local time.
- The shipped example `config/tune/ctx-kv-batch.yaml` should no longer mark
  runs dirty on a desktop session with GPU memory in use: its foreign-memory
  limit is 1000 MiB, not 300. Not yet re-run live.

## [0.7.1] - 2026-12-20

Measurements that Phase 7 left open, recorded in
`docs/research/phase-7-spikes.md`, and the two fixes they showed.

### Added

- Spike S5: the KV cache formula matches the server's load log exactly (0 %
  error for f16, q8_0, q4_0 and a mixed pair, at 2048, 4096 and 16384).
- Spike S6: the noise of this machine, 20 baseline runs of the 1.7B: tokens/s
  sd 1.06 (1.0 %), warm first-token time 26.7 ms, a setting change costs
  2.90 s (sd 0.27 s). Written into `docs/runtime.md`.
- `tune plan` warns when `max_tokens` divided by the assumed speed is under
  10 s and energy per token is a response: the power reading is smoothed over
  about 2.4 s, so the energy of short requests reads low.

### Changed

- Spike S7 is now recorded, not inferred: the server pads the context to a
  multiple of 256 with flash attention on and off, and the reload check
  accepts every value tried.

### Fixed

- The foreign-GPU-memory check no longer counts the scratch model's own
  memory. The memory in use is read right after the models are unloaded and
  before the scratch preset loads; that value is the foreign use. The shipped
  `config/tune/ctx-kv-batch.yaml` (limit 300) should now run (covered by unit
  tests; not re-run on the GPU after the fix), and a program that really
  holds more than the limit still marks the run dirty. The baseline waits
  until the memory stops falling (at most 5 s) so a model that is still being
  freed does not read as foreign use. A failed cooldown read keeps the
  baseline and its limit check.
- The KV estimate and the model fit check round the context up to a multiple
  of 256 before the formula, as the server allocates it (one shared rule,
  `padded_context`, also used by the reload check).

## [0.7.0] - 2026-12-20

Phase 7: `crisol tune` finds good server settings by measurement, with
small designed experiments. Decision record: ADR-0035 (accepted).

### Added

- `crisol tune plan|noise|run|report|choose|confirm|apply FILE`: plan a
  two-level factorial design with center points and replicates, measure the
  baseline noise, run one block of about 20 minutes at a time (resumable),
  analyse effects, choose the best point under limits, confirm it by
  measurement with a quality guard, and write a preset only after a passing
  confirmation (never overwriting one). Each command that uses the GPU says
  how long it takes and asks first (`--yes` skips the question).
- Setting `tune_dir` (environment `CRISOL_TUNE_DIR`, default
  `~/.local/share/crisol/tune`): one folder per experiment with `runs.csv`,
  `samples.csv`, `confirm.json` and `applied.csv`.
- The example experiment `config/tune/ctx-kv-batch.yaml` (context size, KV
  cache type and ubatch for chat on `qwen3-1.7b-q8_0`).
- The `GpuSensor` port and its `nvidia-smi` adapter: power, temperature,
  clocks, utilization, throttle reasons and memory, read between stream
  chunks.

### Changed

- Tuning: the GPU sensor reads power from the "Power Samples" block of
  `nvidia-smi -q -d POWER` when `power.draw` is `[N/A]` (spike S2b), and
  `GpuReading.power_w` is `None` when no power is known instead of 0.
- `crisol tune run` first runs the corner of the design that is most likely
  not to fit, when it has no record yet, and prints it as "worst corner
  checked first". A corner that cannot load now stops the command in one run
  instead of failing in the middle of a block.
- `crisol tune run` and `crisol tune noise` say "unavailable" for a response
  the experiment asked for and nobody measured (such as `power_w` on a GPU
  that does not report power), never `0`.
- Docs: Phase 2 (the reflection loop) is dropped from the plan, not deferred
  (ADR-0034); the text stays in the plan as history. The server stays
  deferred (ADR-0022, Phase 8, relevant but low priority). The expected
  order after Phase 7 is Phase 10, then Phase 9.

### Fixed

- `crisol tune confirm` keeps the numbering of its own runs once they are
  on record, so a second call resumes the block instead of repeating it,
  and the time estimate no longer counts finished runs as pending.

- `tune` accepts the context size that llama-server reports rounded up to a
  multiple of 256 (for example 3072 for `--ctx-size 2896`), so the reload
  check no longer times out on sizes that are not multiples of 256. The 256
  padding is inferred, not recorded (spike S7; recorded in 0.7.1).

### Notes

- The slow live test (one block on a throwaway llama-swap) passed on the real
  GPU in 16 s after the reload fix.
- Not measured yet: the noise of this machine (spike S6) and the KV formula
  against the load log (S5); see `docs/backlog.md` (recorded in 0.7.1).

## [0.6.1] - 2026-12-19

Phase 6, step 2: `crisol bench eval` scores models on small public quality
sets. Decision record: ADR-0033. The full real run on the user's GPU is
deferred (see `docs/runtime.md`, "Real numbers", which also has a short
20-item run with thinking off for the 1.7B and the 8B).

### Added

- `crisol bench eval` sends the items of IFEval, GSM8K and BFCL to each model
  and prints how many each suite passed with a 95 percent range. Options:
  `-m` (repeatable), `--presets`, `--suite` (repeatable), `--limit N`,
  `--think/--no-think`, `--provider` and `--csv`.
- The results go to their own file, `~/.local/share/crisol/eval.csv`
  (setting `eval_csv`, environment `CRISOL_EVAL_CSV`), one row per item. A
  `run_id` column tells one `bench eval` entry from the next, and a truncated
  reply (cut at the token limit) is marked.
- `crisol bench eval` prints one line per finished item while an entry runs
  (`  ifeval 12/97 ifeval-136 passed`, with `(truncated)` for a cut reply).
- `crisol bench eval` asks before a run of more than 60 items per model (no
  `--limit`, or a limit that leaves more): it prints the entries and items,
  warns it can take hours with thinking on, and asks `Run it?` (default No).
  `--yes` skips the question; without a terminal and without `--yes` the
  command stops with exit 1 instead of waiting.
- `crisol bench eval report` prints pass counts with their ranges by model,
  preset and suite, with the change against the base model.
- `crisol bench eval compare A B --suite S` compares two ids item by item
  and calls them different only after an exact sign test.
- A chat request can offer OpenAI tools (`ChatRequest.tools`, one JSON text
  per tool) and the tool calls the model made come back as `ToolCall`s on the
  final chunk and on the result.
- The copied sets, with `NOTICE` and an `ATTRIBUTION.md` and license text in
  each folder under `config/bench/`: IFEval (97 prompts, Apache-2.0), GSM8K
  (50 problems, MIT) and BFCL (40 items, Apache-2.0), each pinned to an
  upstream commit.

### Changed

- The model-id helpers of `bench` moved to `bench_models.py` so `bench` and
  `bench eval` share them.
- `bench eval` sends `cache_prompt: false`, as `bench` does.

## [0.6.0] - 2026-12-19

Phase 6, step 1: `crisol bench` is repeatable and comparable, and the numbers
can be read side by side. Decision record: ADR-0032.

### Added

- `crisol bench` does one discarded warmup and then `--repeat N` measured
  requests per prompt (3 by default) and stores the median, with the spread
  `(max - min) / median * 100` for generation and prompt speed.
- `crisol bench --think/--no-think` turns thinking on or off for the run; the
  switch, the context size and the preset are recorded in each row.
- `crisol bench -m A -m B` benches several models in one run, and `--presets`
  adds every preset of each base model.
- `crisol bench` checks that a `model:preset` id exists in the registry before
  sending anything.
- `crisol bench report` prints a table by model, preset and case, with the
  presets next to the base model, the change against the base, and a `*` on
  noisy rows (one repeat or a spread above 10%).
- New CSV columns: `think`, `ctx`, `preset`, `vram_baseline_mb`,
  `server_build` (from `system_fingerprint`, `b<build>-<commit>`), `repeats`,
  `gen_spread_pct`, `prompt_spread_pct`, `vram_after_case_mb`, `wall_ttft_s`
  (client-side time to the first token) and `load_s` (warmup time when the
  model was not loaded).
- The VRAM baseline is read once per run, only when nothing is running.

### Changed

- The CSV header is the schema version. A file with an older header is read
  as it is and rewritten with the new header on the next append; an unknown
  header raises an error and the file is not touched.
- The VRAM reading is named `vram_after_case_mb` (one reading after the case,
  not a peak). The legacy `peak_vram_mb` column stays in the header and is
  empty in new rows.
- `ttft_s` is documented as the server's prompt-evaluation time; the wait the
  user sees is `wall_ttft_s`.

### Fixed

- `crisol bench` sends `cache_prompt: false` on every request (warmup and
  repeats), so repeats of a prompt no longer hit llama-server's prompt cache.
  Before, repeats reported a near-zero prompt eval and a wrong prompt speed
  (about 11 ms instead of 204 ms for 2016 tokens on a 1.7B model).
  Generation speed was not affected. Normal chat keeps the cache on.
- The `*` note of `crisol bench report` says that rows from before this
  version were single runs, which is why old rows are marked noisy.
- `crisol bench` warns on standard error when a plain name is not in the
  registry (it is still used as a llama-swap id) and when `--presets` finds
  no presets for a model; the help no longer says every id is checked.
- `crisol bench` reads the context size from `--ctx-size=N` and `-cN` too,
  takes the last occurrence as llama-server does, and ignores 0; a wall
  clock that steps back during a reply no longer stops the run.
- The chat footer and `crisol model show` call the server's prompt
  processing time "prompt eval" instead of "to first token", which it is
  not; `crisol bench` already used the right words.
- `crisol bench report` fits a 100-column terminal: the default table has 13
  columns and `--wide` adds `spread %`, `base MiB`, `build`, `date` and
  `fingerprint`. A long model id folds onto the next line instead of ending
  in an ellipsis.
- `crisol bench --model <base>:<typo>` fails with a short message from the
  registry check instead of an error from llama-swap.

## [0.5.1] - 2026-12-19

### Fixed

- The `qwen3-1.7b-q8_0:agent` preset is 40960 tokens, not 49152:
  llama-server caps `--ctx-size` at the trained context of Qwen3-1.7B, so
  the real window was already 40960 and `crisol doctor` reported it below
  the agent window. Run `crisol model apply` to regenerate the runtime file.

## [0.5.0] - 2026-12-19

Phase 5a: connect VS Code (Continue.dev and the Copilot Chat custom endpoint)
to the local models. New guide: [docs/editor.md](docs/editor.md). It was tried
by the user in a real VS Code session on 2026-12-19 with Copilot Chat in the
Local harness: Agent mode answers with `Qwen3 1.7B · agent`. Continue was tried
on the same day: chat works, agent edits failed (see
[docs/backlog.md](docs/backlog.md)), and edit and apply are untested;
tool-call quality is unverified.

### Fixed

- `crisol <command> --help` shows the command summary instead of the raw
  reST docstring fields (`:param`, `:returns:`, `:rtype:`, `:raises`).

### Added

- `docs/editor.md`: setup of Continue and Copilot Chat, the three real-run
  settings, the `--write` safety rules, the `doctor` editor checks and
  `--deep`, tab completion, troubleshooting, the known limits and the
  UNVERIFIED items, and the manual session checklist.

- Tab completion of model ids: `crisol chat --model`, `crisol bench
  --model`, `crisol model show|pull|set|remove`, `crisol runtime unload`
  and `crisol connect continue|copilot --model` complete the aliases and runtime ids of `config/models.yaml`, and
  `<id>:<preset>` after the colon. Install it with `crisol
  --install-completion`. It never prints a traceback: any error (for
  example a broken models file) gives no candidates. Bash caveat, checked
  in a throwaway interactive bash: bash's default `COMP_WORDBREAKS`
  contains `:`, so `<id>:` and `<id>:lo` give no candidates (Typer's
  script does not rejoin the words). The ids and the part before the colon
  work. To complete after the colon, add
  `COMP_WORDBREAKS=${COMP_WORDBREAKS//:}` to `~/.bashrc` before the
  completion script is loaded; then `qwen3-8b-q4_k_m:l` completes to
  `qwen3-8b-q4_k_m:long`. Crisol does not edit your `~/.bashrc`.
- `crisol doctor --deep` (opt-in): also sends the requests the editors
  send, which loads a model: a streamed chat, a forced tool call,
  `/v1/completions`, `/infill` (a clear "not supported" is a WARN) and one
  request to a preset id. It loads a model and the preset probe can swap
  the one that is loaded now, so it is the one doctor mode that is not
  read-only. A stream whose lines read `data:` with no space is accepted.
  Without `--deep` nothing is sent. With the fake
  runtime, or no model in the registry, it adds one skipped WARN.
- `crisol doctor` now prints an "Editor" heading before the editor checks,
  and `--json` gives every check a `group` field (`server` or `editor`).
- `crisol doctor` gains six editor checks over `GET /v1/models` (no model
  is loaded): the endpoint answers, every generated id is listed, tool-use
  models advertise `function_calling` (WARN, key name unverified),
  `context_length` is advertised and not below the window, a 401 is
  reported as a key problem, and "Editor agent context" warns only when
  no tool-use entry (model or preset) has the 40000 tokens that VS Code
  agent mode needs (it sends about 36k before you type); otherwise it is
  PASS and names the entries that work and the tool-use models below it. They are skipped
  with the fake runtime.
- A llama-server "request exceeds the context" reply (HTTP 400,
  `exceed_context_size_error`) is reported as "the request is larger than
  the model's context (36441 > 16384 tokens); use a model or preset with a
  larger context".
- `config/models.yaml`: `qwen3-1.7b-q8_0` gets an `agent` preset at 49152
  tokens of context, served as `qwen3-1.7b-q8_0:agent`, for VS Code agent
  mode. The base models stay at 16384 (the 8 GB limit).
- `crisol connect continue` and `crisol connect copilot` print one warning
  line to standard error (never standard output, also with `--write`) when
  no listed tool-use entry (model or preset) has the 40000 tokens VS Code
  agent mode needs. It uses the same decision as the doctor check.
- `crisol connect continue [--model M]... [--presets]` prints a Continue
  `config.yaml` for the local models to standard output (nothing is
  written).
- `crisol connect continue --write [--path P] [--yes]` merges the models into
  `~/.continue/config.yaml` (or `--path`) after saving a
  `config.yaml.bak-<time>` backup: other keys and models stay, same-name
  models are skipped (`--yes` replaces them), an unusable file exits 1
  unchanged. Rewriting drops the file's YAML comments (the backup keeps
  them). The write is as safe as the Copilot one: checked temp file,
  atomic swap, old file kept on any failure.
- `crisol connect copilot [--model M]... [--presets]` prints a Copilot Chat
  `chatLanguageModels.json` group (vendor `customendpoint`, the shape VS
  Code writes, tab-indented, no `apiKey`) to standard output and where to
  paste it to standard error (nothing is written). `maxOutputTokens`, the
  key and tool-calling quality are marked UNVERIFIED.
- `crisol connect copilot --write [--editor code|insiders|vscodium]
  [--path P] [--yes]` merges the group into VS Code's
  `chatLanguageModels.json`: other groups stay, same-id models are skipped
  (`--yes` replaces them), empty placeholder models are dropped. It saves a
  `chatLanguageModels.json.bak-<time>` backup, checks a temp file and swaps
  it in atomically; a file with comments or that is not a JSON array exits 1
  untouched, and on any failure the old file stays. Named VS Code profiles
  need `--path`.
- Both `--write` commands follow a symlinked file (the link stays and the
  real file is updated; a dangling link exits 1), refuse a file that is not
  UTF-8 with a clear message, and abort with "changed while writing; run
  again" when the file changed between reading and replacing it. An empty
  or blank `chatLanguageModels.json` counts as `[]`.
- `crisol connect` with the default fake registry points at
  `CRISOL_REGISTRY=yaml` instead of the model-add hint.
- `config/models.yaml` accepts the optional `editor_roles` (chat, edit, apply,
  autocomplete) and `capabilities` (tool_use) on a model; `model set` keeps
  them. Without `capabilities`, `tool_use` is derived from `--jinja`;
  `capabilities: []` opts out.

## [0.4.1] - 2026-12-18

`crisol ui` and `crisol ui start` now wait for Open WebUI before opening the
browser, and the docs and diagrams are refreshed.

### Changed

- Documentation: the README, architecture and walkthrough diagrams are cut
  into small ones with few crossing arrows. The README, `docs/architecture.md`
  (Phase 4 flows), `docs/runtime.md`, `docs/plan.md` and `docs/backlog.md` are
  brought up to date with v0.4.0 and the `crisol ui` wait.

### Fixed

- `crisol ui` and `crisol ui start` wait (up to 30 s) until Open WebUI
  answers before opening the browser, so the first start no longer shows a
  connection error page. They say it is still starting on a timeout.
  `crisol ui open` notes when Open WebUI does not answer yet.
- `crisol connect copilot --write --yes` over models that are already
  identical now prints only `unchanged <path>`, not a `replaced:` line.

## [0.4.0] - 2026-12-18

Phase 4: model management from the CLI. `config/models.yaml` is now the
single source of truth: `crisol model add|set|remove` edit it, `crisol model
pull` checks the fit and downloads a GGUF, and `crisol model apply` generates
`deploy/runtime/llama-swap.yaml` from it. Presets (`<base>:<preset>`) give a
model variants that share one GGUF, `crisol runtime` shows and unloads loaded
models, and `doctor` gains two model checks. One-time step for existing
setups: run `crisol ui start` so the llama-swap container is recreated with the
new config directory mount. Run end to end by hand on 2026-12-18 on a
throwaway llama-swap with Qwen3-0.6B Q8_0 (add, pull, apply, chat with a
preset id, runtime, doctor, remove); the paths listed in
`docs/runtime.md` as unverified have not been run.

### Added

- `crisol ui` with no subcommand starts Open WebUI (it does nothing new if
  it is already running) and then opens it in the browser. If the start
  fails, the error is shown and the browser is not opened.
- `crisol model list` prints one row per base model and preset (id, file
  present or missing, size, context, roles, effective ttl) and ends with
  "llama-swap config is out of date: run 'crisol model apply'" when the
  generated config would differ from `llama-swap.yaml` (or says it is
  missing). `crisol model show <id>` prints the effective parameters of a
  full id plus the numbers `crisol bench` saved for it in `bench.csv`. Run
  with `registry: yaml` to see `config/models.yaml`; files are looked up in
  `models_dir`.
- `crisol model add <id>` and `crisol model set <id>` edit
  `config/models.yaml` only. `add` with a new base id (strict lowercase
  `<family>-<size>-<quant>`) registers a model (`--file`, `--repo`,
  `--source-file`, `--revision`, `--ctx-size`, repeatable `--flag` and
  `--role`, `--ttl`, `--alias`); `add` with `<base>:<preset>` creates a
  preset on a registered base. `set` changes an existing base or preset and
  fails on an unknown id, so a typo never creates one. A change that would
  make the file invalid writes nothing. The rest of the file is kept byte
  for byte (CRLF included); only the comments inside the edited entry are
  lost. They end with "run 'crisol model apply'".
- `crisol model remove <id>` deletes a model's file, presets or entry:
  `<base> --file`, `<base> --presets`, `<base> --all`, or `<base>:<preset>`
  for one preset (no flag). `--file` and `--all` refuse while the model or
  any of its presets is loaded, and when llama-swap cannot be asked;
  `--presets` and `<base>:<preset>` need no llama-swap. It refuses a file
  that another entry uses and a file not on disk (`--all` finishes anyway
  and says the file was already missing). `models.yaml` is written first,
  the file last. It never writes the llama-swap config.
- `crisol model pull <id>` checks that the model fits before it downloads.
  Only the start of the GGUF is fetched with HTTP Range requests (4 MiB,
  doubled up to 64 MiB) to read the header, then weights plus KV cache are
  checked against the VRAM. A model that does not fit is refused unless
  `--force`; `--dry-run` checks and downloads nothing (exit 1 if it does
  not fit); `--vram 8GiB` checks against other hardware; `--force` without
  `--vram` skips the check and needs no GPU. A model with `--n-cpu-moe`
  prints "not estimated" and is not blocked. Progress is shown.
- `crisol model apply [--yes]` generates the llama-swap config from
  `models.yaml`, validates it with `llama-swap -validate` when a container
  is running (a config llama-swap rejects changes nothing on disk;
  otherwise it writes it and says "NOT validated") and writes it only if it
  changed. When the change would unload a running model it asks "this
  unloads <model>; continue? [y/N]" (also when llama-swap cannot be asked);
  `--yes` or `-y` skips the question and declining exits 1 without writing.
- `crisol runtime status` shows the loaded models with their state and idle
  ttl (the configured value) and the GPU memory when `nvidia-smi` can be
  read. `crisol runtime unload <model>` and `crisol runtime unload --all`
  unload and name what was unloaded; with neither it prints a hint and
  unloads nothing. There is no `restart` (ADR-0028).
- `crisol doctor` has two new checks. "Model files present" warns for each
  registered model whose GGUF is not in the models folder, with `crisol
  model pull <id>` or `crisol model remove <id> --all`, and says which ids
  have no `source`; a `file` in a subfolder is reported as not checked.
  "Models folder matches the container" warns when `CRISOL_MODELS_DIR`
  differs from `MODELS_DIR` in the `.env` next to the llama-swap config, and
  says "not checked" when it cannot tell. Both are WARNs, never FAILs.
- Model ids are `<family>-<size>-<quant>` with an optional `:<preset>`
  (ADR-0027). Parsing is lenient so old ids such as `code-moe` work; new
  base ids must be canonical. A preset shares the base's GGUF and has its
  own flags, context and ttl.
- `config/models.yaml` accepts optional `file`, `source`, `flags`, `ttl`
  and `presets` per model and a top-level `shared` block. A preset inherits
  the model's ttl; precedence is preset, then model, then `shared.ttl`.
- Settings `model_download` (`http` default, `hub`, `fake`;
  `CRISOL_MODEL_DOWNLOAD`) and `models_dir` (default `~/models`;
  `CRISOL_MODELS_DIR`), and `build_model_store` in bootstrap. The choice is
  explicit, with no fallback. `HF_TOKEN` is read from the environment, kept
  secret and never shown in repr or logs.
- `HttpModelStore` (HEAD for size and SHA-256, `Range` resume of
  `<name>.part`, SHA-256 verification, atomic rename; a file without an LFS
  digest is refused) and `HubModelStore` over `huggingface_hub`, installed
  with `pip install 'crisol-ai[hf]'` (ADR-0026, imported on first use). The
  `ModelStore` port has `read_head` (ADR-0025).
- A generator that writes the llama-swap config from `models.yaml`: one
  entry per model and preset, an explicit `--ctx-size`, no groups. The
  write is atomic and change-only, so identical content is never rewritten.
  A GGUF header reader (versions 2 and 3) and a fit check (weights plus KV
  cache plus a fixed 656 MiB overhead; f16, q8_0 and q4_0 caches) back
  `pull`.

### Changed

- `crisol ui up` is now `crisol ui start` and `crisol ui down` is now
  `crisol ui stop` (renames of the v0.3 commands). The old names are gone,
  with no aliases. `crisol ui open` is unchanged.
- `config/models.yaml` is stricter. Unknown keys are an error naming the
  file and key, so an existing file loads unchanged only if it has no extra
  keys. A duplicate runtime id (presets included), an `id` with a `:preset`
  part and a preset id equal to another alias are errors. `flags` may not
  set `--ctx-size`/`-c` or `--model`/`-m` in any spelling, and `file` must
  be a plain relative name.
- Compose mounts the config's directory (`./:/app/cfg:ro`, with
  `--config /app/cfg/llama-swap.yaml`) instead of the single file. Crisol
  writes the config by rename, which a single-file mount never saw, so
  llama-swap's watcher did not reload it. Now a changed config reloads
  within about 2 seconds and unloads the running model. One-time step: run
  `crisol ui start` so the container is recreated. A slow test with a
  throwaway container guards the rename trap.

### Fixed

- `crisol chat --model <id>:<preset>` (and `bench`) accept a preset id
  of a registered model; an unknown base or preset says which part.
- `model apply` only says it unloads the running model when one was loaded;
  `model remove` no longer repeats the id; `model pull` prints a line per
  10% when output is not a terminal; `runtime unload <id>` says
  `not loaded: <id>` for an idle model.
- `doctor`: the models-folder check says it compares the `.env` next to
  the config (not the container), and the orphaned-GPU warning says the
  process may belong to another llama-swap instance.
- `crisol model list` shows `default_model` first and marks it `(default)`;
  the rest keep the order of `config/models.yaml`, which is the priority
  order (documented in the file header and `docs/runtime.md`).
- `crisol ui up` no longer refuses to run when port 3001 is held by
  Crisol's own Open WebUI container; it runs the idempotent `compose up -d`
  (needed for the one-time llama-swap recreate).
- `crisol ui up` with port 3001 busy and Docker unreachable now says Docker
  could not be queried to tell whether the port is Crisol's own Open WebUI
  (and to run `crisol ui open` or stop what uses the port), instead of
  claiming something else holds it.
- `doctor` reads one Compose `.env`, the one next to the configured
  llama-swap config, for both "Image pinned" and "Models folder matches the
  container". The folder check resolves a relative `CRISOL_MODELS_DIR`
  against the working directory, expands `~`, `$VAR` and `${VAR}` in
  `MODELS_DIR`, and follows symlinks on both sides, so equal folders no
  longer warn. It stays a WARN.
- Compose: the `command:` of llama-swap is wrapped, and a comment (also in
  ADR-0024) says the whole `deploy/runtime` folder is mounted read-only, so
  `.env` and `compose.yaml` are visible to llama-swap; keep secrets out.
- The `code-moe` placeholder is removed from `config/models.yaml` and
  `deploy/runtime/llama-swap.yaml`, so `doctor` no longer warns forever
  about a missing file and `model list` is not cluttered. The idea is kept
  as `docs/examples/models-moe.yaml` (`--n-cpu-moe`, source, context).
- `doctor` orphaned GPU process hint names `crisol runtime unload --all`
  (the old `unload-all` did not exist) and a recreate command built from
  the configured llama-swap config directory.
- The llama-swap container probe reads stdout only, so Compose warnings on
  stderr no longer make a stopped container look running. A probe timeout
  gives NOT_VALIDATED and a `llama-swap -validate` timeout raises
  `ConfigInvalid` instead of a raw `TimeoutExpired`.
- The GGUF reader raises `InvalidGguf` (naming the file) for every
  malformed input, and split GGUF files are rejected. `ModelSource.file`
  must be a plain file name, and `flags` items are checked word by word
  (`-c5` and `-m5` are rejected).

### Documentation

- `docs/runtime.md` has the id grammar legend, what a preset is and a model
  management section (the `add`, `pull`, `apply` flow, the two files, the
  one-time migration, `model_download`, folders and the known limits).
- ADR-0024 to ADR-0028 record the generated config and compose mount,
  the `ModelStore` port, the optional `huggingface_hub`, presets, and the
  runtime commands; the plan has the Phase 4 decisions.

## [0.3.2] - 2026-12-17

### Added

- A live smoke test for Open WebUI (`uv run pytest -m slow
  tests/integration/test_live_open_webui.py`). It skips when port 3001 is
  busy; see `docs/runtime.md`.
- Research report `docs/research/tuning-and-benchmarks.md` (sources for the
  future Phase 6 benchmarks and Phase 7 constrained tuning; nothing
  implemented).

## [0.3.1] - 2026-12-17

### Changed

- Open WebUI now listens on `http://127.0.0.1:3001` instead of port 3000,
  which other local projects often use. If an Open WebUI is already
  running, run `crisol ui down` and then `crisol ui up` to move it. The
  Open WebUI data volume and your account are kept.

## [0.3.0] - 2026-12-14

Phase 3: a model registry in `config/models.yaml` and Open WebUI on
llama-swap (`crisol ui up`), with doctor checks. The reflection loop and
`crisol server` are deferred (ADR-0022). The onboarding goal now excludes
downloads (ADR-0023). Measured downloads: the 8B model about 40 minutes
(2380 s) and the 1.7B Q8_0 model about 15 minutes at about 2 MB/s; the Docker
install and image pulls were not timed.

### Added
- Documentation only: `Qwen3-1.7B-Q4_K_M.gguf` (Unsloth re-quantization,
  1.11 GB, Apache-2.0) is described in `docs/runtime.md` as an alternative
  first-run model. It is not configured.
- A small first-run model: `qwen3-1.7b-q8_0`, the official
  `Qwen/Qwen3-1.7B-GGUF` file `Qwen3-1.7B-Q8_0.gguf` (1,834,426,016 bytes,
  Apache-2.0), in `deploy/runtime/llama-swap.yaml` and `config/models.yaml`
  (same context 16384 and ttl 900 as the 8B). It is the default chat model;
  the 8B is the documented opt-in upgrade.
- Doctor checks for Open WebUI: "Open WebUI reachable" (GET on port 3000
  within 2 s; a WARN, never a FAIL, with `crisol ui up` and a note to wait on
  the first start) and "Image pinned" (WARN when `LLAMA_SWAP_TAG` or
  `OPEN_WEBUI_TAG` in `deploy/runtime/.env` is missing, empty or floating).
  Both appear in `--json`; WARNs keep exit code 0. With the fake runtime
  nothing is probed or read, so both WARN "skipped: fake runtime" instead of
  a false PASS. When the `.env` cannot be read the WARN names the absolute
  path tried and says to run from the checkout root. The `.env` reader
  accepts `export NAME=value` and drops an inline ` # note` after an
  unquoted value, like docker compose.
- `crisol ui up|down|open`: `up` starts llama-swap and Open WebUI through
  `deploy/runtime/compose.yaml`, `down` removes only the Open WebUI
  container (llama-swap and the chat volume stay), `open` opens
  `http://127.0.0.1:3000`. Short errors for a missing docker, a failing
  compose (with its exit code) and a busy port 3000. Run it from the
  checkout root.
- `YamlModelRegistry` and `config/models.yaml`: aliases, llama-swap ids and
  roles in a file. Select it with the settings `registry: yaml` (default
  `fake`) and `models_file`. A bad file is a `ConfigError` naming the file
  and the entry.
- Open WebUI in `deploy/runtime/compose.yaml`: pinned image
  (`OPEN_WEBUI_TAG` in `.env.example`), loopback only on port 3000,
  no model backend other than llama-swap (it may still download embedding
  models on first use), Ollama, telemetry and update check off, background
  title/tag generation off, data in a named volume.

### Changed
- BREAKING: the alias and llama-swap id `chat-dense` is now
  `qwen3-8b-q4_k_m` (ids are `<family>-<size>-<quant>`, lowercase), and the
  default chat model is `qwen3-1.7b-q8_0`. Migration: replace `chat-dense`
  in `CRISOL_DEFAULT_MODEL`, `default_model` in
  `~/.config/crisol/config.yaml`, `--model` flags and your own
  `config/models.yaml` entries; to keep the 8B as the default, set
  `default_model: qwen3-8b-q4_k_m`. Older sections of this file and the ADRs
  keep the old name as history.
- The onboarding goal changed (user decision, 2026-12-14): instead of
  "under 15 minutes", the setup excluding downloads is timed and the
  downloads are reported, not capped (ADR-0023).
- Docs: Phase 2 deferred, `serve` renamed `server` in the plan (ADR-0022).
- Docs: README status, quickstart (warm-cache timings plus the measured
  model download, about 40 minutes; the rest of the cold start is not timed), architecture diagram with
  `YamlModelRegistry`, Open WebUI and `crisol ui`, and a deferred-GIF note. Open WebUI v0.14.0 was run live once; notes updated.

### Fixed
- Unit tests no longer depend on `CRISOL_*` variables exported in the shell.

## [0.2.0] - 2026-12-13

Phase 1: chat, `doctor`, `bench` and the thinking switch, run against a real
llama-swap v280 with Qwen3-8B on an RTX 4060 (8 GB).

### Changed
- `deploy/runtime/llama-swap.yaml`: `chat-dense` uses Qwen3-8B Q4_K_M
  (`Qwen3-8B-Q4_K_M.gguf`, context 16384). `docs/runtime.md` has a "Models"
  section with the source, checksum and download command. `code-moe` keeps
  its placeholder.

### Fixed
- A server that refuses the thinking switch (400/422) now gets a hint in
  the error: set `think: true` or drop `--no-think`.
- `crisol chat` no longer shows extra blank lines between the model's
  thinking and a reply that starts with newlines.
- A request for a model that llama-swap v280 does not know now raises
  `ModelNotFound`. v280 answers 404 "no router for requested model", which
  was reported as a generic provider error.

### Added
- ADR-0021: reasoning text and the thinking switch.
- `crisol chat --no-think` turns the model's thinking off. `--think` only
  cancels `think: false` from the settings; otherwise the server default
  applies (it sends nothing). The `think` setting (`CRISOL_THINK`, `think:` in the config,
  default true) sets the default for `chat` and `bench`. It is sent to
  llama-server as `chat_template_kwargs.enable_thinking`. With Qwen3-8B a
  short question went from 268 tokens to 4.
- `crisol chat` shows the model's thinking dimmed and in italics, then a
  blank line, then the reply. A reply that only thinks (a small
  `max_tokens`) is no longer blank. The thinking is never sent back to the
  model in later turns.
- The provider keeps the model's thinking text (`reasoning_content` from
  llama-server) apart from the reply: `ChatChunk.reasoning` and
  `ChatResult.reasoning`. The reply text is unchanged.
- `uv run pytest -m slow` runs the LLMProvider and ModelRuntime contracts,
  and a few checks of the deploy config, against a real llama-swap at
  `CRISOL_BASE_URL` (default `http://127.0.0.1:8080/v1`). They skip when no
  server answers, and leave every model unloaded. `make check` skips them.
- `deploy/runtime/install-prereqs.sh`: installs Docker Engine, the Compose
  plugin and the NVIDIA container toolkit on Ubuntu-based systems (uses the
  Ubuntu codename, asks before removing conflicting packages). Flags
  `--dry-run`, `--yes`, `--verify`. `make docker-setup` runs it as a dry
  run unless `ARGS` is set. See "Docker setup" in `docs/runtime.md`.
  `--upgrade` updates only the installed packages and restarts docker if
  any changed (`make docker-setup ARGS="--upgrade --yes"`).
- `make setup`: installs the Python dependencies (`uv sync`, no sudo).
- Docs: `docs/runtime.md` (idle policy, tuning with `bench`, the Open
  WebUI background-request gap), ADR-0003 to ADR-0008, and a README
  quickstart with troubleshooting for `doctor`.
- `crisol bench [--model] [--provider]`: runs the fixed prompts of
  `config/bench/prompts.yaml` (short and long) through a model and prints
  generation speed, prompt speed, time to first token and VRAM in use. It
  appends one CSV row per prompt to `~/.local/share/crisol/bench.csv` and
  unloads the models at the end. Each row has a fingerprint of the model's
  launch command (llama-swap macros expanded), so runs stay comparable after
  a flag change. Settings `bench_prompts` and `bench_csv`.
- `deploy/runtime/llama-swap.yaml`: a `code-moe` model (a ~30B-A3B MoE with
  `--n-cpu-moe 28`, a starting point to tune with `bench`). Replace the
  `<moe-30b-a3b>` placeholder with your GGUF file name.
- `crisol doctor`: one line per check (PASS/WARN/FAIL, with a fix hint
  when the check has one; skipped checks and crashes have none) and a
  summary. Exit code 1 when a check is a FAIL, 0
  otherwise. `--json` prints only a JSON document (`ok`, and `checks` with
  `name`, lowercase `status`, `message`, `fix_hint` or null). `--provider`
  as in `chat`.
- Doctor residency checks: a model that never unloads (read from the
  llama-swap config), more than one model running, and a GPU process while
  no model runs. Two new settings: `llama_swap_config` (the llama-swap
  YAML to read, default `deploy/runtime/llama-swap.yaml`) and `hardware`
  (`fake` or `nvidia-smi`, env `CRISOL_HARDWARE`).
- `crisol chat`: streams a model's reply in the terminal, one-shot or as a
  conversation (`--model`, `--provider`), with a footer of tokens and speed.
  Errors print a short message and exit 1. With `provider: fake` it answers
  with a fixed reply.
- OpenAI-compatible provider (`provider: openai_compat`): chat and streaming over
  HTTP, with errors translated to domain errors. Works with llama-swap.
- Hardware detection: `NvidiaSmiDetector` reads GPUs, VRAM, driver and GPU
  compute processes from `nvidia-smi`, and RAM from psutil. No GPU gives an
  empty list, not an error.
- Model runtime: `LlamaSwapRuntime` (`runtime: llamaswap`) lists, reports and
  unloads models through llama-swap, and `FakeRuntime` does the same in memory.
  Unloading an unknown model id raises `ModelNotFound`.
- Shell completion for the CLI (`crisol --install-completion`).

### Changed
- `LlamaSwapRuntime` list calls (`available`, `running`) give up after 5 s
  instead of 60 s, so a hung server no longer blocks `doctor` for a minute.
  Unloading still waits up to 60 s.

### Fixed
- `crisol bench` writes each CSV row as soon as its prompt finishes, so a
  failure on a later prompt (such as a timeout loading a model) no longer
  loses the earlier results.
- `crisol bench`: if unloading the models fails while another error is
  being reported, the original error is kept (the unload failure is added
  as a note).
- `crisol bench` warns on standard error when the provider is real but
  the runtime is `fake` (fingerprint `unknown`, made-up VRAM, no unload).

## [0.1.0] - 2026-12-08

The skeleton: the architecture, its guards and the first domain pieces, all
running on fakes. Nothing talks to a model yet.

### Added
- Project skeleton: uv, `src` layout, ruff (79 columns), mypy `--strict`,
  pytest, and a GitHub Actions workflow that runs `make check`.
- Architecture rules as import-linter contracts, checked in CI (ADR-0002).
- Domain entities with validation: `Message`, `ChatRequest`, `ChatResult`,
  `ChatChunk`, `Usage`, `Timings`, `GenerationOptions`, `ModelSpec`.
- Domain ports with contract tests: `LLMProvider` and `ModelRegistry`.
- Fakes: `FakeLLMProvider` (scripted, deterministic streaming) and
  `InMemoryRegistry`.
- `Settings`: a YAML file overridden by `CRISOL_*` environment variables,
  with `config/crisol.example.yaml`.
- Composition root (`bootstrap.py`) that builds the fake provider and registry.
- `crisol version` command.
- ADRs 0001, 0002, 0017 and 0018, and the plan in `docs/plan.md`.
- `docs/architecture.md`, `docs/backlog.md`, `docs/dod.md` and
  `docs/salvage.md`.

[Unreleased]: https://github.com/Adrian-Toledano/crisol/compare/v1.1.1...HEAD
[1.1.1]: https://github.com/Adrian-Toledano/crisol/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.6...v1.1.0
[1.0.6]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.5...v1.0.6
[1.0.5]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Adrian-Toledano/crisol/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.12.2...v1.0.0
[0.12.2]: https://github.com/Adrian-Toledano/crisol/compare/v0.12.1...v0.12.2
[0.12.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.6...v0.10.0
[0.9.6]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.5...v0.9.6
[0.9.5]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.4...v0.9.5
[0.9.4]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.8.1...v0.9.0
[0.7.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Adrian-Toledano/crisol/releases/tag/v0.1.0
