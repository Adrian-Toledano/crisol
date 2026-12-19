# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Compose mounts the config's directory (`./:/app/cfg:ro`, with
  `--config /app/cfg/llama-swap.yaml`) instead of the single file. Crisol
  writes the config by rename, which a single-file mount never saw, so
  llama-swap's watcher did not reload it. Now a changed config reloads
  within about 2 seconds and unloads the running model; `model apply` says
  so instead of asking for a recreate. One-time step: run `crisol ui up`
  so the container is recreated with the new mount. A slow test with a
  throwaway container guards the rename trap.

- `doctor` orphaned GPU process hint names `crisol runtime unload --all`
  (the old `unload-all` did not exist) and a recreate command built from the
  configured llama-swap config directory instead of a hard-coded restart.
- `model add|set|remove` keep CRLF line endings in `models.yaml`; the file was
  read with universal newlines, so a CRLF file was rewritten as LF.
- `model remove <base> --all` removes the presets and the entry when the GGUF
  is already gone from disk, and says the file was already missing; `--file`
  alone on a missing file is still an error.
- `model set` with the values a model already has says "nothing changed"
  instead of "updated" and writes nothing.

### Changed

- `model add|set|remove` now only edit `models.yaml`; they no longer write
  `llama-swap.yaml` or call docker, so editing the registry never reloads
  llama-swap or unloads the running model. They end with "models.yaml
  updated; run 'crisol model apply' to load it into llama-swap".
  `remove --presets` and `remove <base>:<preset>` no longer need llama-swap
  to be reachable; `--file` and `--all` still refuse while the model is
  loaded. `crisol model apply` now writes the config.

### Documentation

- Checkpoint B1 decisions were recorded in ADR-0024, 0025, 0026 and 0028 and
  in the Phase 4 section of the plan: the image entrypoint enables
  `-watch-config` but the single-file mount hides our rename write until
  commit 71, the `pull` fit-check traffic and exit codes, `remove`
  semantics, the `models.yaml` writer, and the known limits.
- Editing `models.yaml` is split from applying it to llama-swap (ADR-0024,
  update 2026-12-18; plan commits 68a-68c): `model add|set|remove` only
  edit the registry, and `crisol model apply` generates the llama-swap
  config, because any write to that file unloads the running
  model. The stale doctor `RESTART_HINT` is noted as a B2 item.

### Added

- `crisol doctor` has two new checks. "Model files present" warns for each
  registered model whose GGUF is not in the models folder, with
  `crisol model pull <id>` or `crisol model remove <id> --all`, and says
  which ids have no `source`; a `file` in a subfolder is reported as not
  checked, not as missing. "Models folder matches the container" warns when
  `CRISOL_MODELS_DIR` differs from `MODELS_DIR` in the `.env` next to the
  llama-swap config, and says "not checked" when it cannot tell. Both are
  WARNs, never FAILs.
- `crisol runtime status` shows the loaded models with their state and
  idle ttl (the configured value; llama-swap does not report the time
  left) and the GPU memory when `nvidia-smi` can be read, and says so when
  it cannot. `crisol runtime unload <model>` unloads one model and
  `crisol runtime unload --all` every model, naming what was unloaded. With
  neither it prints a hint and unloads nothing. An unknown id or an
  unreachable llama-swap is `error: ...` with exit 1. There is no
  `restart` (ADR-0028). The `model remove` refusal now names the real
  command.
- `crisol model list` ends with "llama-swap config is out of date: run
  'crisol model apply'" when the config the generator would write now
  differs from `llama-swap.yaml`, and says when that file is missing; it
  prints nothing extra when they match. A registry the generator cannot use
  is reported as "not checked" and does not fail the list.
- `crisol model apply` generates the llama-swap config from `models.yaml`,
  validates it with `llama-swap -validate` when a container is running
  (a config llama-swap rejects changes nothing on disk; otherwise it writes
  it and says "NOT validated") and writes it only if it changed ("already up to date" otherwise). When the change would
  unload a running model it asks "this unloads <model>; continue? [y/N]"
  (also when llama-swap cannot be asked which model is loaded); `--yes`
  skips the question and declining exits 1 without writing. It prints the
  compose recreate hint after a write; when nothing changed it adds the
  same hint as a condition ("if llama-swap still serves an older config"),
  because an earlier apply may not have reached the container yet.
- `crisol model remove <id>` deletes a model's file, presets or entry, in
  independent parts: `<base> --file` deletes only the GGUF (the entry
  stays and shows as missing), `<base> --presets` deletes the presets,
  `<base> --all` deletes the file, the presets and the entry, and
  `<base>:<preset>` deletes that one preset (no flag; flags on a preset id
  are an error, as is a bare `<base>`). `--file` and `--all` refuse
  while the model or any of its presets is loaded in llama-swap, and when
  llama-swap cannot be asked; `--presets` and `<base>:<preset>` work while
  it is loaded. It also refuses to delete a file that another entry uses, a base
  with no file, or a file that is not on disk. Writes go in a safe order:
  `models.yaml` first (other text byte for byte; the comment lines right
  above a deleted entry go with it), then the file last. It never writes
  the llama-swap config.

- `crisol model add <id>` and `crisol model set <id>` edit
  `config/models.yaml` only. `add` with a new base id
  (strict lowercase `<family>-<size>-<quant>`) registers a model
  (`--file`, `--repo`, `--source-file`, `--revision`, `--ctx-size`,
  repeatable `--flag` and `--role`, `--ttl`, `--alias`); `add` with
  `<base>:<preset>` creates a preset on a registered base. `set` changes an
  existing base or preset by its full id and fails on an unknown id, so a
  typo never creates one. A new `models.yaml` that would be invalid changes
  nothing on disk. The rest of the file is kept byte for byte; only the
  comments inside the edited entry are lost. They end with "run 'crisol
  model apply'" to load the change into llama-swap.

- `crisol model pull <id>` checks that the model fits before it downloads
  the file. The GGUF header is inside the file, so only its start is
  fetched with an HTTP Range request (4 MiB, doubled up to 64 MiB until
  the metadata is complete), then the fit check runs with the KV cache
  type and context of the model. A model that does not fit is refused
  unless `--force`; `--dry-run` checks and downloads nothing (exit code 1
  if it does not fit, as the real pull would); `--vram 8GiB` checks
  against other hardware instead of the detected VRAM; `--force` without
  `--vram` skips the check and needs no GPU. A model with
  `--n-cpu-moe` prints "not estimated" and is not blocked. Progress is
  shown during the download. `ModelStore` gains `read_head` (ADR-0025
  amendment).

- `crisol model list` prints one row per base model and preset (id,
  file present or missing, size, context, roles, effective ttl), and
  `crisol model show <id>` prints the effective parameters of a full id
  (`base` or `base:preset`) plus the numbers `crisol bench` saved for it in
  `bench.csv` (latest row and run count per case, or "no bench runs yet").
  Read-only. Run with `registry: yaml` to see `config/models.yaml`; the
  files are looked up in `models_dir`.

- Settings `model_download` (`http` default, `hub`, `fake`;
  `CRISOL_MODEL_DOWNLOAD`) and `models_dir` (default `~/models`;
  `CRISOL_MODELS_DIR`), and `build_model_store` in bootstrap. The choice
  is explicit: there is no fallback, and `hub` without the extra fails at
  first use with the install command. `HF_TOKEN` is read from the
  environment, kept secret and never shown in repr or logs.

- `HubModelStore`: an optional downloader over `huggingface_hub`, installed
  with `pip install 'crisol-ai[hf]'` (ADR-0026). The library is imported
  on first use; without it the error gives the install command. Size and
  SHA-256 come from the hub metadata, the SHA-256 is always re-checked
  after the download, and the library's hidden `.cache/` folder is never
  listed as a model.

- `HttpModelStore`: downloads GGUF files from Hugging Face with a HEAD
  for size and SHA-256 (`x-linked-size`, `x-linked-etag`), `Range`
  resume of `<name>.part`, SHA-256 verification and an atomic rename. A
  file without an LFS digest is refused.

- `ModelSource.file` must be a plain file name (letters, digits, `.`,
  `_`, `-`; no path, no `..`, no leading `-` or `.`). `remove()` of a path
  raises `ModelFileNotFound`. `FakeModelStore` refuses empty content.

- `flags` items are checked word by word: `--x 1 -c 5` is rejected, and so
  are attached values such as `-c5` or `-m5`.

- The GGUF reader raises `InvalidGguf` (naming the file) for every
  malformed input: huge skipped lengths, nested arrays, zero or negative
  head counts. Split GGUF files (`-00001-of-0000N`) are rejected.

- `config/models.yaml` accepts optional `file`, `source`, `flags`, `presets`
  per model and a top-level `shared` block. Unknown keys are now an error
  naming the file and key, so an existing file loads unchanged only if it
  has no extra keys.
- `config/models.yaml` is stricter: a duplicate runtime id (presets
  included), an `id` with a `:preset` part, and a preset id equal to
  another alias are errors. `flags` may not set `--ctx-size`/`-c` or
  `--model`/`-m` in any spelling (`-c 5`, `--ctx-size=5`), and `file` must
  be a plain relative name (letters, digits, `.`, `_`, `-`, `/`). The
  `code-moe` placeholder is now `moe-30b-a3b-Q4_K_M.gguf` (no angle
  brackets) in `config/models.yaml` and `deploy/runtime/llama-swap.yaml`.
- `config/models.yaml` accepts an optional `ttl` (seconds, at least 1) per
  model and per preset. A preset inherits the model's ttl; precedence is
  preset, then model, then `shared.ttl`.
- An atomic, change-only file write for the generated llama-swap config:
  identical content is not rewritten, so it never triggers a reload.
- The generated llama-swap config is checked with `llama-swap -validate`
  inside the running container (candidate on stdin) before it replaces the
  live file. An invalid config raises with llama-swap's message and leaves
  the live file untouched. Without docker or a running container the check
  is skipped and reported as "not validated".
- A GGUF header reader (versions 2 and 3, `struct` only) that returns
  layers, attention and KV heads per layer, head dimensions, trained
  context and file size without reading tensors or tokenizer arrays. A bad
  file raises `InvalidGguf` naming the path.
- A fit check (weights plus KV cache plus a fixed 656 MiB overhead against
  available VRAM) for f16, q8_0 and q4_0 caches. It returns a result
  instead of raising when a model does not fit; `--n-cpu-moe` models are
  reported as not estimated.

### Fixed

- The llama-swap container probe reads stdout only, so Compose warnings on
  stderr no longer make a stopped container look running (which made the
  config write fail with docker's error). A probe timeout now gives
  NOT_VALIDATED; a `llama-swap -validate` timeout raises `ConfigInvalid`
  ("timed out") instead of a raw `TimeoutExpired`. `ExecResult` now has
  separate `stdout` and `stderr` and lives in
  `crisol.infrastructure.exec_result`.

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

[Unreleased]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.2...HEAD
[0.3.2]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Adrian-Toledano/crisol/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Adrian-Toledano/crisol/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Adrian-Toledano/crisol/releases/tag/v0.1.0
