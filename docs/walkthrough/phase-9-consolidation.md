# Walkthrough: consolidation (Phase 9)

Release `v0.9.0`, PR #48, ADR-0037. Phase 9 adds no feature. It reviews the
code Phases 1-10 left behind, removes what nothing uses, merges the copies of
the same code, and splits the biggest module. The rule for every commit:
behavior and public text (`--help`, settings, CSV headers) stay identical.

Read from the code on branch `phase-9` (`git diff 7b31d9e...HEAD`). The
timing and metric results live in the PR #48 description and in the local
`design.csv`/`perf.csv`; I did not re-run them, so every claim about speed
here is unverified. Nothing was run against a real server.

## The big picture

```mermaid
flowchart TD
    subgraph before ["Before"]
        b1["bootstrap.py (one module, about 1,000 lines)"]
    end
    subgraph after ["After"]
        ep["entrypoints/cli"] -->|import the group module| bp
        subgraph bp ["bootstrap/ (lazy facade)"]
            init["__init__.py<br/>HOME_OF_NAME, __getattr__"]
            grp["ports, container, models, runtime,<br/>ui, doctor_sources, tune, perf"]
            init --> grp
        end
        grp --> app["application"]
        app --> dom["domain<br/>ConfigError, EvalSuite,<br/>ProbeGroup, ProbeStatus"]
        app --> csv["application/csv_store.py<br/>shared CSV append"]
        cfg["config/settings.py"] --> yml["crisol/yaml_file.py<br/>shared YAML reader"]
        grp --> infra["infrastructure"]
        infra --> yml
    end
    before -.-> after
```

Layers touched: all of them. `domain` gains `ConfigError` and three enums.
`application` gains `csv_store.py` and loses dead functions. `bootstrap`
becomes a package. A new top-level module `crisol/yaml_file.py` sits beside
the layers so `config` and `infrastructure` can both use it.

## Reading order

1. [docs/research/phase-9-method.md](../research/phase-9-method.md): the
   review rules (principles 1-5, including "code or tests, never both").
2. [docs/adr/0037-bootstrap-as-a-package.md](../adr/0037-bootstrap-as-a-package.md) (
   ): why and how `bootstrap` was split.
3. [bootstrap/__init__.py](../../src/crisol/bootstrap/__init__.py):
   `HOME_OF_NAME` and `__getattr__`, the lazy facade. Then one group, for
   example [bootstrap/runtime.py](../../src/crisol/bootstrap/runtime.py)
   (19 lines) and [bootstrap/tune.py](../../src/crisol/bootstrap/tune.py).
4. [domain/errors.py](../../src/crisol/domain/errors.py) (`ConfigError`) and
   the contracts in [pyproject.toml](../../pyproject.toml)
   (`[[tool.importlinter.contracts]]`).
5. [yaml_file.py](../../src/crisol/yaml_file.py): `read_yaml_file`,
   `parse_yaml`, `parse_yaml_bytes`, `dump_block_yaml`.
6. [application/csv_store.py](../../src/crisol/application/csv_store.py):
   `append_lines`, `migrate_header`, `is_missing_or_empty`.
7. [domain/evals.py](../../src/crisol/domain/evals.py) (`EvalSuite`) and
   [domain/perf.py](../../src/crisol/domain/perf.py) (`ProbeGroup`,
   `ProbeStatus`).
8. [application/perf/commit_rows.py](../../src/crisol/application/perf/commit_rows.py):
   `rows_of_commit`, `ambiguity_message`.
9. [scripts/design_metrics.py](../../scripts/design_metrics.py) and
   [docs/research/phase-9-metrics.md](../research/phase-9-metrics.md): how
   the shape of the code is measured.
10. [.github/workflows/ci.yml](../../.github/workflows/ci.yml) and
    [docs/plan.md](../plan.md) plus the archived `docs/research/plan-phase-*.md`.

## Decisions worth understanding

- **bootstrap is a package with a lazy facade (ADR-0037).** The old module
  was about 1,000 lines and every command paid for loading every group's
  builders (the ADR says about 350 ms of start-up). Now one module per
  group (`ports`, `container`, `models`, `runtime`, `ui`,
  `doctor_sources`, `tune`, `perf`). `from crisol.bootstrap import X` still
  works because `__getattr__` looks `X` up in `HOME_OF_NAME` and imports only
  that module. Entrypoints import from the group module. A test
  (`tests/unit/test_bootstrap_facade.py`) fails if a listed name does not
  resolve. Tests patch a name where it is used, via
  `tests/unit/bootstrap_support.py`. A later commit also keeps
  `domain.models` off the CLI import path.
- **ConfigError lives in the domain.** It moved to `domain/errors.py` so
  `application` and `infrastructure` can raise or catch it without importing
  `config`. The new contracts forbid `application` and `infrastructure` from
  importing `crisol.config`. The re-export from `config.settings` was
  removed afterwards, so the `CHANGELOG.md` line that says it is "still
  importable" is stale (check it before release).
  The "Entrypoints wire through bootstrap" ignore now reads
  `crisol.bootstrap.** -> crisol.infrastructure.**`.
- **One YAML reader.** `yaml_file.py` takes a `fail` callable so each caller
  raises its own error type, with the file named. Settings now reports an
  unreadable or non-mapping file as `ConfigError`. It sits outside the
  layers on purpose; check the `[[tool.importlinter.contracts]]` for how it
  is allowed.
- **One CSV store.** The bench, eval, tuning and perf CSV writers go
  through `csv_store.append_lines`: one write per append, header only when
  the file is new or empty, an unknown header refuses and keeps the file.
  `safe_write` also reuses the shared atomic temp-file writer.
- **Enums instead of strings.** `EvalSuite`, `ProbeGroup`, `ProbeStatus` are
  `StrEnum`, so the on-disk spelling does not change. `EVAL_SUITES`,
  `PROBE_GROUPS`, `PROBE_STATUSES` are derived from them. A fix commit keeps
  enum reprs out of the suite error message.
- **A short sha that fits two commits is an error.** `rows_of_commit`
  raises `PerfError` and `ambiguity_message` lists each candidate, instead
  of silently mixing two commits in `report`/`compare`/`profile`.
- **Dead code removed** (each with its tests, in separate commits):
  `free_vram`, `compute_effects`, `read_samples`, `clean_leftovers`,
  `render_comparison`, `probe_durations`, `ChatSession.reset`,
  `extract_answer`, `CHECKED_IDS`, `THROTTLE_COLUMN`, `SUITE_BFCL`. The
  helper `unavailable_tools` moved from `src/` to the tests, its only user.
  Also dropped: the unused domain facade and a few wrappers.
- **Dependencies removed:** `fastapi`, `uvicorn` (runtime; the server is
  deferred), `openai`, `pytest-cov` (dev). Dev `huggingface-hub` was
  dropped and then **restored** (commit `b66d159`): it is also in the
  optional `hf` extra, but mypy needs it installed to type the hub adapter
  `infrastructure/modelstore/hub_store.py`.
- **Tests-only cleanups.** Shared helpers replace copies (`cli_support.py`,
  `message_support.py`, `tool_support.py`, contract-harness factory), the
  two connect write-failure files merged into
  `test_connect_write_failures.py`, and later "pin" commits add tests for
  mutation survivors (commit_rows, yaml_file, bootstrap facade, safe_write,
  perf csv). Source stayed byte-identical in those commits.
- **Docs consolidation.** Released phases 4, 5, 6, 7 and 10 of `plan.md`
  moved to `docs/research/plan-phase-N.md`; stale plan items, `salvage.md`
  and reflection-loop leftovers were removed; the README command table is
  one line per command; the doctor check table has one home; archived and
  review-time documents are marked.
- **"A commit changes code or tests, never both."** Refactors change
  `src/` only and the old tests pass untouched, which is the proof that
  behavior did not change. Test commits leave `src/` identical. By
  `git diff --name-only` these non-merge commits touch both, and are the
  ones to read as exceptions: `7291565`, `22b1c0d`, `c17c3b6`, `d260d1b`,
  `dc1befe`, `306a9dd`, `2e8a08e`, `d20a6fc`, `b142ddd` (refactors that
  could not keep the old tests) and `202d2ed`, `47688be` (behavior fixes).
  I could not find the formal declaration in the repo; the PR #48
  description is where the list is meant to be stated.
- **CI skips markdown-only changes.** `ci.yml` has `paths-ignore: "**.md"`
  on push and pull request, and the `dev` branch trigger is gone. A
  markdown-only PR therefore has no CI run to wait for.

## What the metrics say

`scripts/design_metrics.py` (`make design-metrics`) counts size, churn,
coupling, cycles and "files per change" for four reference changes
(`--repeats`, `cli.help`, `perf_dir`, `GpuSensor`). The page
[phase-9-metrics.md](../research/phase-9-metrics.md) defines them; it holds
no before/after results. The bootstrap split is the one number in the
repo: ADR-0037 gives about 1,000 lines before and group files of 19 to 282
lines after, and about 350 ms of start-up cost. For the measured
before/after figures (`crisol perf compare`, `design-metrics compare`) see
the PR #48 description. These metrics are proxies, not proof.

## Things to find in the code

- Which function imports a group module when you ask the package for a
  name, and which test fails when a name has no home?
- Why does `read_yaml_file` take a `fail` argument instead of raising one
  error type?
- Which `[[tool.importlinter.contracts]]` stops `application` from
  importing `config`?
- What happens in `append_lines` when the existing header is unknown?
- Where is the string `"refused"` now defined for `perf.csv` statuses?
- Which function raises when `crisol perf compare abc` fits two commits,
  and what does the message list?
- Why does `pyproject.toml` still list `huggingface-hub` in the dev group?

## Unverified or open

- All performance and design-metric results: see the PR #48 description.
- The `CHANGELOG.md` line about `ConfigError` being importable from
  `crisol.config.settings` no longer matches the code.
- The exact set of declared commit exceptions was not
  confirmed against the PR text.
