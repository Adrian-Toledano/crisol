# Phase 9 design metrics

`scripts/design_metrics.py` (`make design-metrics`) measures the shape of the
code the same way every time, so the effect of a refactor is a number. It is
standard library only. It writes `design.csv` next to `perf.csv`
(`$CRISOL_PERF_DIR/design.csv`, default
`~/.local/share/crisol/perf/design.csv`). The header is the schema, rows are
only appended, and the file is replaced atomically. It takes a few seconds, so
it never asks first.

## How to run

```
make design-metrics ARGS="measure"
make design-metrics ARGS="measure --mutants mutants.txt --coverage-json cov.json"
make design-metrics ARGS="compare <sha_a> <sha_b>"
make design-metrics ARGS="compare <sha_a> <sha_b> --full"
```

Take `measure` before any refactor (the baseline) and after each stage-2
group. Commit the tree first: rows are tagged with `HEAD`, and the numbers
describe the working tree, not the commit, when it is dirty. `--mutants FILE`
holds lines `module count` (survivors per module, from `mutmut results`).
`--coverage-json FILE` is the output of `coverage json`. Without them those
metrics are skipped. `compare` accepts short shas, prints the value of each
sha, the ratio b/a and a verdict; without `--full` it shows only the `all`
rows and the rows that changed.

## Columns

`timestamp` (aware ISO with offset), `git_sha` (full), `metric`, `scope` (a
file path from the repository root, a layer, a name, or `all`), `value`
(number), `unit`, `note`.

## Metrics

| Metric | Scope | Better when | What it counts |
| --- | --- | --- | --- |
| `size_lines` | file, `all` | lower | lines of each `src/crisol` file |
| `size_files` | layer, `all` | lower | Python files per layer (`root` is the top level) |
| `size_ports` | `all` | neutral | `Protocol` classes in `domain/ports.py` |
| `size_settings_keys` | `all` | lower | annotated fields of `Settings` |
| `size_cli_commands` | `all` | neutral | `.command(...)` and `.add_typer(...)` calls in `entrypoints/cli` |
| `size_cli_options` | `all` | lower | `typer.Option(...)` calls in `entrypoints/cli` |
| `size_dependencies` | `runtime`, `optional`, `dev` | lower | entries in `pyproject.toml` |
| `size_doc_pages` | `all` | neutral | `docs/**/*.md` files |
| `churn_commits` | file | lower | commits touching the file in the last 200 commits that touch `src/` (note: its current lines) |
| `churn_lines` | file | lower | lines added plus removed in those commits |
| `coupling_fan_in` | file | neutral | modules of the package that import it |
| `coupling_fan_out` | file | lower | modules of the package it imports |
| `coupling_cycles` | `all` | lower | back edges found by a depth-first search (note: the first cycle) |
| `files_per_change` | reference name | lower | files in `src/` and `tests/` that name it |
| `mutation_survivors` | module, `all` | lower | surviving mutants (optional input) |
| `coverage_percent` | file, `all` | higher | line coverage (optional input) |

A neutral metric prints `changed` instead of better or worse: more ports or
pages is not good or bad by itself.

## The proxy limits

- Everything is a count from the text of the tree, not a measure of how easy
  the code is to change. A low number is evidence, not proof.
- Coupling comes from `ast` imports inside `src/crisol`. Imports inside
  functions and under `TYPE_CHECKING` count. A name reached by a dynamic
  import, and a package `__init__` that re-exports, can hide or add edges.
- A cycle is counted once per back edge of a depth-first search, so two
  cycles that share an edge can count as one.
- CLI commands are found by `ast`. A command registered in a loop or from a
  table (as `lazy.py` does) counts once per call site, not once per command.
- Churn follows paths. A renamed file starts a new history, and a deleted
  file has no row.
- `files_per_change` is a dry run: it counts files that mention the name, not
  the files an edit would really touch. A name used as a plain word inflates
  it; a change that needs a file that never names the thing deflates it. The
  tests of the script itself are not counted.
- Mutation survivors and coverage are only as current as the file you pass.

## The reference changes

Four changes of different kinds, fixed so the figure can be compared across
shas. Each row is the thing a change of that kind touches.

| Kind | Name | What it stands for |
| --- | --- | --- |
| CLI option | `--repeats` | adding or renaming an option of a command |
| Probe | `cli.help` | adding a `crisol perf` probe |
| Setting | `perf_dir` | adding a key to `Settings` |
| Port | `GpuSensor` | adding or changing a port and its fakes |

The list lives in `REFERENCE_CHANGES` in the script. A test checks that this
page names each one. Change the list only with a new baseline.
