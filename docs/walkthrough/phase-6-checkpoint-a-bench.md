# Walkthrough: repeatable benchmarks (Phase 6, checkpoint A)

Plan commits 91-102 on branch `phase-6`, plus the fix commits after them
(`f13f319`, `bc8936d`, `466f443`, `6b338a7`, `33d4356`, `5a02575`, `63ec41c`,
`3696e87`). See them with `git log --oneline main..phase-6`. The decision
record is [ADR-0032](../adr/0032-bench-csv-schema-and-vram-method.md).

After this, `crisol bench` does one warmup and several measured requests per
prompt, stores medians and a spread, can bench several models or presets in
one run, and `crisol bench report` prints a table that compares them. Files
written by older versions still work.

## The big picture

```mermaid
flowchart LR
    cli["entrypoints/cli/bench.py<br/>bench_command, run_bench"] --> runner["application/bench/runner.py<br/>BenchRunner"]
    runner --> prov["LLMProvider<br/>(last chunk: usage, timings, fingerprint)"]
    runner --> rt["ModelRuntime<br/>VRAM, idle check"]
    runner --> res["domain/bench.py<br/>BenchResult"]
    cli --> csv["application/bench/results_csv.py<br/>append_results, migrate_header"]
    boot["bootstrap.py<br/>Container.write_file"] -->|atomic writer| cli
    csv --> file[("bench.csv")]
    rep_cli["entrypoints/cli/bench_report.py<br/>report_command"] --> rep["application/bench/report.py<br/>build_report"]
    rep --> csvr["results_csv.py<br/>read_results"]
    csvr --> file
    oc["openai_compat/_stream.py, _wire.py<br/>parse_fingerprint"] --> prov
```

Layers touched: `domain` (`BenchResult` fields, `ChatChunk.server_fingerprint`,
a port invariant), `infrastructure/openai_compat` (reads
`system_fingerprint`) and `fakes`, `application/bench` (runner, CSV, report),
`entrypoints/cli` (`bench`, `bench report`), and `bootstrap.py` (one injected
function).

## Reading order

1. [domain/bench.py](../../src/crisol/domain/bench.py): `BenchResult`. The
   docstring says what every new field means; read it before any code.
2. [domain/chat.py](../../src/crisol/domain/chat.py): `ChatChunk`
   (`server_fingerprint`, and the reworded `ttft`), then the openai_compat
   side: `parse_fingerprint` in
   [_wire.py](../../src/crisol/infrastructure/openai_compat/_wire.py) and the
   last-chunk assembly in
   [_stream.py](../../src/crisol/infrastructure/openai_compat/_stream.py).
3. [results_csv.py](../../src/crisol/application/bench/results_csv.py):
   `COLUMNS`, `OLDER_HEADERS`, `append_results`, `migrate_header`, then
   `read_results` and `parse_row`.
4. [runner.py](../../src/crisol/application/bench/runner.py): `BenchRunner.run`,
   then `_run_cases`, `_run_case`, `_measure`; then the helpers `summarize`,
   `ctx_of`, `fingerprint_of`.
5. [entrypoints/cli/bench.py](../../src/crisol/entrypoints/cli/bench.py):
   `bench_command`, `run_bench`, `resolve_model_ids`, `expand_presets`,
   `run_entry`, `report_and_save`.
6. [report.py](../../src/crisol/application/bench/report.py): `build_report`,
   `latest_runs`, `make_row`, `find_base`, `is_noisy`.
7. [bench_report.py](../../src/crisol/entrypoints/cli/bench_report.py):
   `report_command`, `COLUMNS`, `make_table`, `print_notes`.
8. [bootstrap/container.py](../../src/crisol/bootstrap/container.py) (a package since 0.9.0, ADR-0037): `Container.write_file`.
9. [test_live_bench.py](../../tests/integration/test_live_bench.py): the
   `slow` test against a throwaway llama-swap.

Then the tests in the same order, under `tests/unit/` (`domain`,
`application/bench`, `entrypoints/cli`). The old-format fixture is
[bench_old_format.csv](../../tests/fixtures/bench_old_format.csv).

## Decisions worth understanding

- **The CSV header is the schema version.** No version column. Each version
  only appends columns, the reader looks cells up by name (a missing column
  is "unknown"), and `append_results` first calls `migrate_header`, which
  rewrites an older known header with padded rows. An unknown header raises
  `BenchCsvError` instead of being overwritten.
- **The atomic writer is injected.** The migration needs an atomic replace.
  Rather than import infrastructure from `application`, the container carries
  `write_file` (defaulting to `write_if_changed`) and the CLI passes it down.
  Tests pass a plain function.
- **Honest VRAM naming.** `peak_vram_mb` was one reading, not a peak, so the
  field is `vram_after_case_mb`. The legacy column stays in the header for
  old files; new rows leave it empty and the reader falls back to it.
  `vram_baseline_mb` is read once, only when nothing is loaded. No polling
  (spike S2 found it adds nothing).
- **Warmup, median, spread.** One discarded warmup, then `--repeat` requests
  (default 3). The stored speed is the median; spread is
  `(max - min) / median` in percent (`summarize`). `is_noisy` flags one
  repeat or a spread over `NOISY_SPREAD_PCT`.
- **The bench runs with the prompt cache off.** `ChatRequest.cache_prompt`
  (default True) is sent as `cache_prompt: false` by the adapter, and only
  `BenchRunner` sets it, so repeats measure prompt eval and not the cache.
  The fake provider records its requests so tests can assert it.
- **Two first-token times.** `ttft_s` keeps its name but is the server's
  prompt-evaluation time (`prompt_ms`) and its docs now say so.
  `wall_ttft_s` is client-measured to the first chunk with text. `load_s` is
  the warmup's wall time, only when the model was idle before the run, so it
  is approximate.
- **`bench report` is a Typer subcommand with a compact default.** `bench`
  is a callback group (`invoke_without_command=True`); `report_command` is
  attached to it. The default table fits a normal terminal and hides columns
  marked `wide=True`; `--wide` shows them, `--all` lists every run instead of
  the latest per combination. Each preset row is compared with its base model
  (`find_base`).
- **ctx is parsed from the cmd.** `ctx_of` reads the last of `--ctx-size N`,
  `--ctx-size=N`, `-c N`, `-cN`, as llama-server does; 0 or junk is unknown.
- **Several models per run, stop at the first failure.** `--model` repeats,
  `--presets` adds `<base>:<preset>` ids. Names are validated before any
  request (`resolve_model_ids`). If one model fails, the run stops, names
  that model on stderr, and keeps the rows already written (each row is
  appended as soon as it exists).
- **Old rows read as one repeat**, so the report marks them noisy, and a note
  explains why (`63ec41c`).

## Things to find in the code

- Which function decides that the baseline VRAM is skipped, and what makes
  `load_s` empty?
- What happens to a half-migrated CSV if the process dies during the
  rewrite, and which module guarantees it?
- Where is `-c4096` (no space) handled, and what does `-c 0` return?
- Why does `ChatChunk` reject a fingerprint on a chunk with `done=False`?
- Which test would fail if `migrate_header` forgot to pad old rows?
- What does a v0.5 crisol do with a v0.6 file? (See the ADR consequences.)

## Unverified

The suite uses fakes, a stub server and temp directories. The `slow` test in
`test_live_bench.py` needs Docker, the pinned image, a GPU and a model file;
it was not run for this page. Also unverified against a real server: that
`system_fingerprint` has the form `b<build>-<commit>` on every llama.cpp
build, and that `load_s` is close to a true load time. The build id was not
compared with `llama-server --version`.
