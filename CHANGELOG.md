# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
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

[Unreleased]: https://github.com/Adrian-Toledano/crisol/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Adrian-Toledano/crisol/releases/tag/v0.1.0
