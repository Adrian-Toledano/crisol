# Walkthrough: bench and docs (Phase 1, checkpoint 4)

Plan commits 26-27: `7cc2cd9` `ConfiguredModel.cmd` with macro expansion
(ADR-0020, not in the plan, user-approved), `71641c3` bench runner, CSV, CLI
and the `code-moe` entry, `057d8e5` docs (`docs/runtime.md`, ADR-0003 to
0008, README quickstart). Then nine fix and test commits
(`git log 057d8e5..HEAD`): `d0ac792` partial rows, `57b04f1` unload error,
`38b5cfa` fake-runtime warning, `550a233` VRAM wording, `b583aeb`
`Timings.ttft_seconds`, and test pins (`4b7b544`, `a0b1318`, `4476b88`,
`567a3c8`). After this, `crisol bench` runs fixed prompts through a model and
appends one CSV row per prompt.

The "release v0.2.0" part of `057d8e5` is deliberately deferred: no version
bump, no tag. It needs a real-server run first.

Nothing here was run against a real llama-swap, GPU or `nvidia-smi`. See
"Not verified" below.

## The big picture

`bench_command` wires the runner, the prompts and the CSV; the runner reports
each result back to the command through `on_result`.

```mermaid
flowchart LR
    cmd["cli/bench.py<br/>bench_command"]
    cases["config/bench_cases.py<br/>load_bench_cases"]
    runner["BenchRunner<br/>application/bench/runner.py"]
    csv["results_csv.py<br/>append_results"]
    file[("bench.csv")]
    prov["LLMProvider"]
    rt["ModelRuntime"]
    hw["HardwareDetector"]
    cfg["ModelConfigSource"]
    rdr["LlamaSwapConfigReader<br/>(cmd + macros)"]

    cmd --> cases
    cmd --> runner
    cmd --> csv
    csv --> file
    runner --> prov
    runner --> rt
    runner --> hw
    runner --> cfg
    cfg -.-> rdr
```

Dotted means "implements". The runner knows nothing about files or the
terminal: it hands each `BenchResult` to a callback, and the CLI prints it
and appends it to the CSV right then.

## Reading order

1. [domain/bench.py](../../src/crisol/domain/bench.py): `BenchCase`,
   `BenchResult` (validation in `__post_init__`).
   [domain/chat.py](../../src/crisol/domain/chat.py): `Timings.ttft_seconds`.
   [domain/models.py](../../src/crisol/domain/models.py): `ConfiguredModel.cmd`.
2. [llamaswap/config_reader.py](../../src/crisol/infrastructure/llamaswap/config_reader.py):
   `read_macros`, `expand_macros`, `read_cmd`, `build_model`. Read ADR-0020
   first: [0020](../adr/0020-configured-model-cmd.md).
3. [application/bench/runner.py](../../src/crisol/application/bench/runner.py):
   `BenchRunner.run`, `_release_after`, `_run_cases`, `_fingerprint`,
   `_run_case`, `_measure`, `_vram_used_mb`, `fingerprint_of`.
4. [application/bench/results_csv.py](../../src/crisol/application/bench/results_csv.py):
   `COLUMNS`, `append_results`, `to_row`, `cell`.
5. [config/bench_cases.py](../../src/crisol/config/bench_cases.py):
   `load_bench_cases`, `read_entries`, `build_case`. Data:
   `config/bench/prompts.yaml`. Settings `bench_prompts`, `bench_csv` in
   [config/settings.py](../../src/crisol/config/settings.py).
6. [entrypoints/cli/bench.py](../../src/crisol/entrypoints/cli/bench.py):
   `bench_command`, `run_bench`, `warn_if_runtime_is_fake`, `make_runner`,
   `resolve_model_id`, `report_and_save`, `format_result`, `fail`.
7. Docs: `docs/runtime.md`, ADR-0003 to 0008 and 0020, README quickstart,
   `deploy/runtime/llama-swap.yaml` (the `code-moe` entry).

Tests that specify behavior: `tests/unit/application/bench/test_runner.py`
and `test_results_csv.py`, `tests/unit/entrypoints/cli/test_bench.py`,
`tests/unit/config/test_bench_cases.py`, `tests/unit/domain/test_bench.py`,
`tests/unit/infrastructure/llamaswap/test_config_reader.py` (macros),
`tests/unit/deploy/test_runtime_files.py`.

## Decisions worth understanding

- **The CSV writer lives in `application/bench` and uses stdlib I/O, with
  no new port.** This is a conscious trade-off. `append_results` calls
  `Path.open` and `csv` directly, so the application layer touches the file
  system. The alternative was a results-store port plus a fake and a contract
  test (plan section 0, P4: no port before it is needed). One file with one
  caller did not justify that. The cost: the runner is pure, but
  `results_csv` is not, and it is tested with `tmp_path`, not a fake.
- **Fingerprint is over the expanded command.** ADR-0020: `cmd` has the
  file's `macros` already substituted, so changing a shared macro flag
  changes every fingerprint. `fingerprint_of` normalizes whitespace, so
  re-wrapping a `|` block does not. It takes the first 12 hex digits of
  SHA-256. A model with no `cmd` (or not in the file) gets `"unknown"`.
- **Unknown `${name}` is left as written.** llama-swap reserves names such
  as `${PORT}`, so the reader does not treat them as errors. A blank or
  non-text `cmd` is a `ModelConfigError`. `cmd` defaults to `None`, so old
  callers and the fake source did not change.
- **Rows are saved as each case finishes (`d0ac792`).** `run` takes an
  `on_result` callback and `_run_cases` calls it after every case. If case 3
  fails, the CSV already has rows 1 and 2. The CLI's `record` closure prints
  and appends; the summary line counts only rows saved.
- **The unload error never masks the run error (`57b04f1`).** `run` always
  releases the GPU. On failure `_release_after` swallows an `Exception` from
  `unload_all` and attaches it with `add_note`; the original error is
  re-raised. After a good run, an unload failure does propagate
  (`ProviderError`), since a GPU left loaded is a real problem.
- **`peak_vram_mb` is one reading of GPU 0 (`550a233`).** Taken after each
  case, while the model is loaded, not a true peak. The column name stayed;
  the docs say what it really is. No GPU gives an empty cell.
- **Fake runtime warning (`38b5cfa`).** With `provider = openai_compat` and
  `runtime = fake`, `warn_if_runtime_is_fake` writes a warning to stderr:
  the fake gives no `cmd`, a made-up GPU and no unload.
- **`Timings.ttft_seconds` (`b583aeb`)** replaces two copies of the
  timedelta-to-seconds conversion (CSV and console).
- **Unknown values are empty in the CSV and "n/a" on screen** (`cell`,
  `show`). Benching never fails because a server omitted a timing.
- **Names resolve leniently.** `resolve_model_id` tries the registry alias,
  then uses the name as a llama-swap id (for example `code-moe`).
- **Prompt errors name the case and the field (`a0b1318`)**, and are
  `ConfigError`, which the CLI turns into one line and exit 1.
- **Release deferred.** CHANGELOG and docs are written, but no version bump
  or tag until the first real-server run (plan commit 18).

## Not verified against a real server

- Nothing ran against real llama-swap, so the real `timings` fields, the
  GPU reading from `nvidia-smi`, and `unload_all` after a bench are untested.
- The `code-moe` entry (`--n-cpu-moe 28`) is a placeholder: GGUF names are
  placeholders and the value is a starting point, not tuned.
- The tuning procedure in `docs/runtime.md` was written, not followed.
- Macro expansion follows our reading of llama-swap's rules (file order,
  `${PORT}` reserved), not a live install.
- Plan commit 18 (first real-server check) is still open.

## Open questions

- The CSV is appended without a lock: two simultaneous runs could interleave
  rows.
- `bench_csv` default is `~/.local/share/crisol/bench.csv`; `bench_prompts`
  is a relative path and depends on the working directory.
- `application/bench` imports `csv` and `pathlib` I/O. Check whether the
  import-linter contracts allow it, and whether a port should come later.

## Things to find in the code

- Which line makes rows of finished cases survive a failure in a later
  case, and which function writes them?
- If `unload_all` raises while the provider already failed, what does the
  user see, and where is the unload error kept?
- Two models differ only in a macro flag. Do their fingerprints differ? Which
  function expands the macro?
- What does `_fingerprint` return for a model that is not in the file?
- What happens to a `${PORT}` in a `cmd`?
- Why is `peak_vram_mb` not a peak? Which method reads it, and which GPU?
- When is the fake-runtime warning printed, and where does it go?
- Where is the CSV header written, and when is it skipped?
- What does an unknown timing look like in the CSV and on screen?
- Which module owns the ttft-to-seconds conversion?
- Where does a bad prompt entry get its error message, and which exception
  type reaches the CLI?
- What is the ADR for "one resident model", and which config rule does it
  require?

## Update after the first real-server run

The first run against a real llama-swap v280 (2026-12-13) went like this.

- `crisol doctor`: 5 passed, 0 warnings, 0 failures.
- Chat: 44 tok/s on `chat-dense`. `crisol bench` wrote its CSV rows.
- After unloading, the GPU went back to 1145 MiB used.
- Fixtures: four are now recorded from the real server
  (`llamaswap_models.json`, `llamaswap_running.json`,
  `llamaswap_running_empty.json`, `llamaswap_stream.sse`). The config yaml
  and the nvidia-smi files are still hand-written.
- Fix 868c634: v280 answers an unknown model with 404 and the text "no
  router for requested model". The provider now maps it to `ModelNotFound`.
- Fix b7d092b: the `LLMProvider.chat` contract no longer requires reply
  text.
- Design gap, not decided: the provider drops `reasoning_content`. With
  Qwen3 thinking on and a small `max_tokens`, `content` can be empty.
- `ttl: 0` meaning "never unloads" is still not verified live.
