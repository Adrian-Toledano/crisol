# Walkthrough: performance measurement (Phase 10)

Plan commits 207-246, release `v0.8.0`, ADR-0036. After this, `crisol perf`
times the product (CLI commands, the model stack, memory, per-function
profile) and `scripts/perf_tooling.py` times the developer's tools. Both
append to the same `perf.csv`. Nothing is optimized: the phase ends with a
baseline in `docs/perf-baseline.md` that Phase 9 re-runs as its "after".

Read from the code on branch `phase-10` (`git diff main...phase-10`). The
numbers in the baseline come from the owner's GPU sittings; I did not
re-run them, so treat them as unverified here.

## The big picture

```mermaid
flowchart LR
    user["crisol perf run / report / compare / profile"] --> cli
    subgraph ep ["entrypoints/cli"]
        cli["perf.py, perf_run.py, perf_report.py,<br/>perf_compare.py, perf_profile.py"]
    end
    subgraph app ["application/perf"]
        probes["cli_probes, stack_probes,<br/>resource_probes"]
        core["timer, stats"]
        csv["perf_csv, profile_csv"]
        out["report, compare, profile"]
    end
    cli --> probes --> core --> csv
    cli --> out --> csv
    boot["bootstrap.py<br/>build_perf_parts"] --> cli
    boot --> sys["infrastructure/perf/system.py<br/>subprocess, git, cpu"]
    probes -->|existing ports| stack["RuntimeControl, LLMProvider,<br/>HardwareDetector"]
    tool["scripts/perf_tooling.py<br/>scripts/mutate_progress.py"] -->|same header| file[("perf.csv")]
    csv --> file
    csv --> prof[("profile.csv")]
```

No new port. Probes use ports that exist. The developer tools stay in
`scripts/` so the shipped package never calls `make` or `gh`.

## Reading order

1. [docs/adr/0036-performance-measurement.md](../adr/0036-performance-measurement.md):
   why two entry points.
2. [domain/perf.py](../../src/crisol/domain/perf.py): `PerfProbe`,
   `PerfSample`, `PerfSummary`, `FunctionProfile`; the allowed groups and
   statuses.
3. [timer.py](../../src/crisol/application/perf/timer.py) and
   [stats.py](../../src/crisol/application/perf/stats.py): `time_runs`
   (injected clock, warmup) and `summarize` (min, median, max).
4. [perf_csv.py](../../src/crisol/application/perf/perf_csv.py): `COLUMNS`,
   `append_rows`, `migrate_header`. The header is the schema.
5. [cli_probes.py](../../src/crisol/application/perf/cli_probes.py): one
   `probe_*` per command; `ui_blocker` decides when `ui start` is refused.
6. [stack_probes.py](../../src/crisol/application/perf/stack_probes.py):
   `probe_load`, `probe_unload`, `probe_swap`, and `run_guarded` with
   `check_foreign_use`.
7. [resource_probes.py](../../src/crisol/application/perf/resource_probes.py):
   `peak_child_rss_mb`, `measure_vram_stages`.
8. [perf_runners.py](../../src/crisol/application/perf/perf_runners.py):
   adapts one injected execute function to the command runner.
9. [perf_catalog.py](../../src/crisol/application/perf/perf_catalog.py):
   `CATALOG`, `select_probes`, `estimate_minutes` (the "this will take N
   minutes" notice).
10. [perf_probes.py](../../src/crisol/application/perf/perf_probes.py):
    runs one catalog probe on the parts `bootstrap.py` built.
11. [report.py](../../src/crisol/application/perf/report.py) and
    [compare.py](../../src/crisol/application/perf/compare.py):
    `render_report`, `render_baseline_doc`, `ranges_overlap`, `verdict_of`.
12. [profile.py](../../src/crisol/application/perf/profile.py) and
    [profile_csv.py](../../src/crisol/application/perf/profile_csv.py):
    `profile_command` over `cProfile`, `build_tables`, `parse_durations`.
13. [perf_profiles.py](../../src/crisol/application/perf/perf_profiles.py):
    profiles `crisol` commands and keeps the result in `profile.csv`.
14. [perf_store.py](../../src/crisol/application/perf/perf_store.py),
    [perf_parts.py](../../src/crisol/application/perf/perf_parts.py):
    the glue (`save_summary`, `write_baseline_doc`, `PerfParts`).
15. [infrastructure/perf/system.py](../../src/crisol/infrastructure/perf/system.py):
    `run_exec` (timeout), `run_peak_kb`, `read_git_sha`, `FileStateGuard`.
16. [entrypoints/cli/perf_run.py](../../src/crisol/entrypoints/cli/perf_run.py)
    (`run_command`, `require_free_gpu`), then `perf_report.py`,
    `perf_compare.py`, `perf_profile.py` and
    [perf.py](../../src/crisol/entrypoints/cli/perf.py).
17. [bootstrap/perf.py](../../src/crisol/bootstrap/perf.py) (a package since 0.9.0, ADR-0037): `build_perf_parts`,
    `build_perf_facts`.
18. [scripts/perf_tooling.py](../../scripts/perf_tooling.py) and
    [scripts/mutate_progress.py](../../scripts/mutate_progress.py), the
    `perf-tooling` and `mutate-progress` targets in the
    [Makefile](../../Makefile).
19. [docs/perf-baseline.md](../perf-baseline.md): the result.

Then the tests in the same order. `tests/integration/test_perf_flow.py`
runs the whole flow on fakes.

## Decisions worth understanding

- **Two writers, one file.** The product and the script both append to
  `perf.csv`. The header is the schema, readers look cells up by name, and
  an older header is upgraded atomically before appending
  (`migrate_header`). The profile CSV reuses the same helpers.
- **A change needs non-overlapping ranges.** `compare` does not compare
  medians: `ranges_overlap` decides, and a probe with zero-width range
  (`has_range`) cannot give a verdict.
- **Refuse rather than mislead.** `check_foreign_use` unloads everything,
  waits for VRAM to settle and returns a refusal note if other programs
  hold the GPU. `ui_blocker` refuses `cli.ui_start` if the port or a
  container is in use. Status values: ok, partial, failed, refused.
- **Time is injected.** Probes take a clock and a `CommandRunner`, so
  unit tests use fakes and never sleep.
- **Memory of a child alone.** `peak_child_rss_mb` reads `ru_maxrss` of
  waited children, so each measurement must run in a fresh process.
- **The profile is inflated by the profiler.** It ranks functions with
  stdlib `cProfile` (no dependency); the overhead is measured and printed.
- **Slow things ask first.** `run_notice` and `estimate_minutes` print the
  expected duration and ask to go on; `--yes` skips the question. The default groups are the `cli` and `memory` probes
  that need neither the stack nor the GPU (`DEFAULT_GROUPS`).
- **`FileStateGuard`** restores config files that a probe such as
  `model apply` touches.

## Things to find in the code

- Which function decides that `crisol perf compare` says "no change", and
  what makes it say nothing at all?
- Where is the first call of a swap separated from the second?
- What happens when `perf.csv` has a header that is not a leading part of `COLUMNS`?
- What exit code does `run_exec` return when a child times out, and for a
  missing binary?
- Which file is written only with `--write-doc`, and what does it record
  about the machine?
- Why does `perf profile tests` run outside the process?

## Unverified or open

- The baseline numbers (real GPU sittings) were not re-run for this page.
- In the baseline, `cli.ui_start` is `refused` (the Open WebUI port was in
  use), and the `tooling.*` rows show `partial` because pytest exited with
  code 1 in that sitting (see `docs/perf-baseline.md`).
- `first_token` and `tokens_per_s` ranges have zero width, so they cannot
  support a `compare` verdict yet.
- `make perf-tooling` check, mutate and ci targets were not timed in the
  baseline.
