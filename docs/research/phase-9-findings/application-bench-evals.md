# Application bench and evals findings

Scope: `src/crisol/application/bench/` (3 files, 1,051 lines) and
`src/crisol/application/evals/` (9 files, 2,409 lines). Read in full. Method:
[../phase-9-method.md](../phase-9-method.md). Churn of the area (commits per
file, `git log --name-only`): `bench/runner.py` 6, `bench/results_csv.py` 4,
`evals/ifeval_checks.py` 2, every other file 1. The area is stable; the ranking
therefore rests on duplication with other areas and on the number of files a
change touches, not on churn.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| bench-evals-01 | One CSV append and header-upgrade routine for bench, evals and perf (and the tuning appenders) | 9, 2, 8 | no | low | M | refactor: share the CSV append and header upgrade (code-only) |
| bench-evals-02 | Bench header chain `LEGACY..V4` + `OLDER_HEADERS` replaced by the prefix rule perf already uses | 5, 9 | yes (headers accepted) | medium | S | refactor: accept any leading part of the bench header (tests-only first, then code-only) |
| bench-evals-03 | CANDIDATE, not proposed: drop `peak_vram_mb` and the V1 to V4 read path | 6, 5 | yes (bench.csv header) | high | S | none until the owner's `bench.csv` is checked |
| bench-evals-04 | The two runners copy `utc_now` and the GPU release-on-error step | 9 | no | low | S | refactor: share the runner release and clock helpers (code-only) |
| bench-evals-05 | Model id join and split (`base:preset`) written inline in 9 places | 9, 2 | no | low | S | refactor: one join and one split for model ids (code-only) |
| bench-evals-06 | A suite is named in 8 places; scoring dispatches by an `if` chain while a table already exists | 2, 9, 6 | no | low | M | refactor: score through the suite table (code-only) |
| bench-evals-07 | `--ctx-size` flag tuple copied 3 times, with a comment that admits it | 9, 3 | no | low | S | refactor: one context-flag constant in domain (code-only) |
| bench-evals-08 | `bench/runner.py`: 4 pure helpers sit beside the class (459 lines, most-changed file of the area) | 7 | no | low | S | refactor: move the pure runner helpers to their own module (code-only) |
| bench-evals-09 | CANDIDATE: `gsm8k.extract_answer` and `CHECKED_IDS` are reached only by tests | 6 | no | low | S | test: ... then refactor: ... (user decides) |

Considered and rejected are listed at the end, each with its reason.

### bench-evals-01: One CSV append and header-upgrade routine for bench, evals and perf

- **Rule or principle:** 9 (third occurrence reached; the copies must always
  change together because they implement one rule, ADR-0032), 2, 8 (fewer
  places to learn).
- **Where:**
  [bench/results_csv.py:78-136](../../../src/crisol/application/bench/results_csv.py#L78-L136),
  [evals/results_csv.py:56-149](../../../src/crisol/application/evals/results_csv.py#L56-L149),
  [perf/perf_csv.py:94-179](../../../src/crisol/application/perf/perf_csv.py#L94-L179),
  also the `is_new` lines of
  [tuning/store.py:97](../../../src/crisol/application/tuning/store.py#L97),
  [tuning/samples.py:74](../../../src/crisol/application/tuning/samples.py#L74),
  [tuning/apply_gate.py:220](../../../src/crisol/application/tuning/apply_gate.py#L220).
- **What is wrong:** `migrate_header` exists three times with the same 12
  lines: read rows, `if header == COLUMNS: return`, refuse an unknown header,
  `padding = [""] * (len(COLUMNS) - len(header))`, write with
  `lineterminator="\r\n"`, `rewrite(path, out.getvalue())`. Only the error
  class differs (`BenchCsvError`, `EvalCsvError`, `PerfCsvError`); the perf copy
  is already generic (takes `columns`). `Rewrite = Callable[[Path, str],
  object]` plus its docstring is also declared three times
  (`bench/results_csv.py:67`, `evals/results_csv.py:45`, `perf/perf_csv.py:60`),
  and perf modules import it from `perf_csv`. `is_new = not path.exists() or
  path.stat().st_size == 0` appears 6 times in `application/` and the same test
  once more (`evals/results_csv.py:117`, `tuning/store.py:127`).
- **Cost of keeping:** a change to the upgrade rule (for example fsync, a
  different padding, a comment on unknown headers) is made in 3 files and the
  copies can drift; the tests are also copied (the bench and perf migration
  tests, `test_results_csv.py:289-350`, and
  `tests/unit/application/perf/test_perf_csv.py`).
- **Benefit of changing:** about 40 lines fewer in this area, one tested place
  for the "never touch a file with an unknown header" guarantee. Files touched
  by a new CSV column: still the CSV module, but the upgrade logic is no longer
  one of them.
- **Churn:** `bench/results_csv.py` 4, `evals/results_csv.py` 1,
  `perf/perf_csv.py` (perf area).
- **Proof:** sameness. `bench/results_csv.py:126-136` vs
  `evals/results_csv.py:139-149` vs `perf/perf_csv.py:165-179`: identical
  except the raised class and, in perf, `columns` as a parameter and the prefix
  test (see bench-evals-02). `git grep -n "lineterminator"` over `src` shows
  exactly these 3 hits; `git grep -n "^Rewrite"` shows 3.
- **Public surface:** no. Same files, same headers, same error messages.
- **Risk:** low. Tests exist for all three (`test_results_csv.py` bench and
  evals, `test_perf_csv.py`, `test_bench.py:1196`). The shared routine takes the
  error class (or a message factory) as a parameter, so no message changes.
  Crosses areas: perf (R-perf) and tuning (R-tuning) own the other copies;
  a single commit would touch them, so it needs those readers' findings to agree.
- **Proposed commit:** `refactor: share the CSV append and header upgrade`,
  code-only (a new module such as `application/csv_file.py` holding `Rewrite`,
  `is_empty(path)`, `upgrade_header(path, columns, rewrite, error)`). Existing
  tests pass untouched. The empty `OLDER_HEADERS` of the eval CSV
  (`evals/results_csv.py:42`, no older version exists, tested only by
  `monkeypatch.setattr(..., "OLDER_HEADERS", ...)` at `test_results_csv.py:184`)
  is deliberately kept: it is the mechanism ADR-0032 promises for the first
  schema change, and deleting it costs more later than it saves now
  (principle 1).
- **Expected effect on execution time:** none measurable (CSV append is
  not on a `crisol perf` probe); a fast-suite effect of one fewer copied test
  file only if the tests are merged later.
- **Effort:** M (3 modules, 1 new, import updates in perf and tuning).
- **Depends on:** none. bench-evals-02 builds on it.

### bench-evals-02: Bench header chain replaced by the prefix rule perf already uses

- **Rule or principle:** 5 (same behavior with less), 9.
- **Where:**
  [bench/results_csv.py:39-65](../../../src/crisol/application/bench/results_csv.py#L39-L65)
  (`LEGACY_COLUMNS`, `V2_COLUMNS`, `V3_COLUMNS`, `V4_COLUMNS`, `COLUMNS`,
  `OLDER_HEADERS`),
  [bench/results_csv.py:126-129](../../../src/crisol/application/bench/results_csv.py#L126-L129),
  compare
  [perf/perf_csv.py:170-172](../../../src/crisol/application/perf/perf_csv.py#L170-L172).
- **What is wrong:** each version is a strict prefix of the next
  (`V2 = (*LEGACY, ...)`, `V3 = (*V2, ...)`, `V4 = (*V3, ...)`,
  `COLUMNS = (*V4, ...)`), and the module docstring says "Each only appends
  columns". Listing four tuples and `OLDER_HEADERS` repeats what
  `header == columns[:len(header)]` states. perf's `migrate_header` already
  uses that rule.
- **Cost of keeping:** every new column needs a new `V5_COLUMNS` constant, a
  new entry in `OLDER_HEADERS`, an edited docstring and a new migration test
  (3 such tests exist: `test_results_csv.py:433`, `:486`, `:529`).
- **Benefit of changing:** a new column becomes one line in `COLUMNS`. About 25
  lines fewer. Files per "add a column": 1 module + 1 test instead of 1 module
  + a growing test chain.
- **Churn:** `bench/results_csv.py` 4 commits, 3 of them added a column.
- **Proof:** sameness of the rule by file:line (above). Every one of the 4 old
  headers is a leading part of `COLUMNS`, so every file accepted today is
  accepted after the change. What differs: a file whose header is a leading
  part of `COLUMNS` but not one of the 4 versions (for example 10 columns) is
  refused today and would be migrated after. That is a looser acceptance, not a
  tighter one, and it is why the surface is `yes`.
- **Public surface:** yes. The set of CSV headers `bench.csv` accepts; the
  header written does not change. The user reads it at the gate.
- **Risk:** medium. The constants are imported by tests
  (`test_results_csv.py:16-19`, `:229-245`), so the tests-only commit comes
  first (replace the constant-chain test with a prefix test, keep the three
  migration tests, mutation survivors per module not growing), then the
  code-only commit.
- **Proposed commit:** `test: specify the bench header prefix rule`
  (tests-only), then `refactor: accept any leading part of the bench header`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** bench-evals-01.

### bench-evals-03: CANDIDATE, not proposed: drop `peak_vram_mb` and the V1 to V4 read path

- **Rule or principle:** 6, 5 (candidate per plan Phase 9, "Unused code").
  Marked only: the owner's own `bench.csv` must be checked before dropping, and
  the user decides at the gate.
- **Where:**
  [bench/results_csv.py:39-47](../../../src/crisol/application/bench/results_csv.py#L39-L47),
  [bench/results_csv.py:155](../../../src/crisol/application/bench/results_csv.py#L155)
  (`to_row` writes `""` for the column),
  [bench/results_csv.py:219](../../../src/crisol/application/bench/results_csv.py#L219)
  (`row.get("vram_after_case_mb") or row["peak_vram_mb"]`).
- **What is wrong:** since ADR-0032 new rows leave `peak_vram_mb` empty; it is
  kept so old files stay valid. The reader still indexes it by `row[...]`, so a
  header without it raises `KeyError` mapped to `BenchCsvError`.
- **Cost of keeping:** one empty cell per row forever, 4 header constants (see
  02), a fallback in `parse_row`, the "legacy" paragraph of the module
  docstring, and a documented column (`docs/runtime.md:682`). Small.
- **Benefit of changing:** a bench header 1 column shorter and about 15 lines
  fewer after 02. Small too.
- **Churn:** the column itself has not changed since ADR-0032.
- **Proof:** it is used. `git grep -n peak_vram_mb` hits: `to_row` (writes empty),
  `parse_row` (legacy fallback), tests `test_results_csv.py:119,483,597-598`,
  fixtures `tests/fixtures/bench_old_format.csv:1` and
  `tests/fixtures/perf/bench.csv:1`, docs (`docs/runtime.md:682`, ADR-0032,
  CHANGELOG, `docs/plan.md:235,1893`). Whether any row in the owner's real
  `bench.csv` still has a value only in that column, or whether the file still
  has a pre-v0.6.0 header, is not known to this reader (the user's data is
  never read). The check the owner can run: `head -1 <bench.csv>` and
  `crisol bench report` on the file after a trial copy.
- **Public surface:** yes. `bench.csv` header, `docs/runtime.md` column table.
- **Risk:** high. Dropping makes old files unreadable (`unknown header`) or
  silently loses VRAM from rows that only have the legacy value.
- **Proposed commit:** none. If the owner confirms the file was upgraded and
  no old value remains: `refactor: drop the legacy peak_vram_mb column`, after
  a one-off migration, with a CHANGELOG line.
- **Expected effect on execution time:** none.
- **Effort:** S once decided.
- **Depends on:** bench-evals-02.

### bench-evals-04: The two runners copy `utc_now` and the GPU release-on-error step

- **Rule or principle:** 9 (copies that must change together: plan section 7
  says every runner always releases the GPU), 2.
- **Where:**
  [bench/runner.py:186-206](../../../src/crisol/application/bench/runner.py#L186-L206),
  [bench/runner.py:361-368](../../../src/crisol/application/bench/runner.py#L361-L368),
  [evals/runner.py:130-150](../../../src/crisol/application/evals/runner.py#L130-L150),
  [evals/runner.py:275-282](../../../src/crisol/application/evals/runner.py#L275-L282).
- **What is wrong:** `_release_after` is the same 8-line method in both runners
  (including the note text `unload_all also failed: ...`), and `utc_now` is the
  same 3-line function. The `run` body shape (`try: ... except BaseException:
  release; raise`; then `unload_all()`) is the same too. `git grep -n "datetime.now"
  src/crisol/application` shows these two and `bootstrap.py` has 3 lambdas
  (`now=lambda: datetime.now(UTC)`, lines 711, 764, 1009); the tuning
  runners release in their own way
  ([tuning/run_one.py:214](../../../src/crisol/application/tuning/run_one.py#L214),
  [tuning/confirm_service.py:277](../../../src/crisol/application/tuning/confirm_service.py#L277)).
- **Cost of keeping:** a change to the release rule (retry, a log line, the
  note wording) must be made in both runners; one of them missing it would leave
  a model loaded after a failed eval, the very thing the rule exists to prevent.
- **Benefit of changing:** about 25 lines fewer; one tested place for the rule.
- **Churn:** `bench/runner.py` 6, `evals/runner.py` 1.
- **Proof:** sameness by file:line above; the method bodies are identical
  character for character (`bench/runner.py:194-206` vs `evals/runner.py:138-150`).
- **Public surface:** no.
- **Risk:** low. Both runners have tests for the release on failure and the
  note; they must pass untouched.
- **Proposed commit:** `refactor: share the runner release and clock helpers`
  (code-only), a function `run_then_release(runtime, action)` in a small
  application module and `utc_now` beside it.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (overlaps R-tuning, which owns the other release code).

### bench-evals-05: Model id join and split written inline in 9 places

- **Rule or principle:** 9, 2 (a change to the id syntax touches many files).
- **Where:** split with `partition(PRESET_SEPARATOR)`:
  [bench/runner.py:250](../../../src/crisol/application/bench/runner.py#L250),
  [bench/report.py:116](../../../src/crisol/application/bench/report.py#L116),
  [evals/runner.py:223](../../../src/crisol/application/evals/runner.py#L223),
  [model_names.py:24](../../../src/crisol/application/model_names.py#L24).
  Join: [bench/report.py:286](../../../src/crisol/application/bench/report.py#L286),
  [evals/report.py:284-293](../../../src/crisol/application/evals/report.py#L284-L293)
  (`full_id`), [model_names.py:34](../../../src/crisol/application/model_names.py#L34)
  (a literal `:` instead of the constant),
  [cli/bench_models.py:73](../../../src/crisol/entrypoints/cli/bench_models.py#L73),
  [cli/completion.py:72](../../../src/crisol/entrypoints/cli/completion.py#L72).
- **What is wrong:** the `base:preset` id is built by `model + (SEP + preset if
  preset else "")` in two reports (the bench one inline, the eval one as
  `full_id`) and by f-strings elsewhere, one of them with a hard-coded colon.
  `domain/models.py:9` owns `PRESET_SEPARATOR` but no function. A second
  `PRESET_SEPARATOR = " · "` is declared in `editor_entries.py:35` (a different
  thing, a display label; named here only so a reader does not merge them).
- **Cost of keeping:** the third occurrence is present; the id syntax is a
  contract between the CLI, the CSV rows (`split_id` exists because old rows
  hold `base:preset` in the model cell) and the server.
- **Benefit of changing:** 2 small functions (`join_id`, `split_id`) in
  `domain/models.py`, stdlib only; the 9 sites shrink to one call each.
- **Churn:** each file 1 to 6.
- **Proof:** `git grep -n "PRESET_SEPARATOR" -- src` lists the sites above; the
  two join bodies are the same expression at `bench/report.py:286` and
  `evals/report.py:293`.
- **Public surface:** no. The id text does not change.
- **Risk:** low; the id handling is covered by the report, runner and
  completion tests. The change crosses areas (domain, cli); it needs the
  domain and cli readers' agreement.
- **Proposed commit:** `refactor: one join and one split for model ids`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### bench-evals-06: A suite is named in 8 places; scoring is an `if` chain next to an existing table

- **Rule or principle:** 2 (files per change: "add a suite"), 9, 6.
- **Where:**
  [evals/runner.py:53-55](../../../src/crisol/application/evals/runner.py#L53-L55)
  and [:285-309](../../../src/crisol/application/evals/runner.py#L285-L309),
  [evals/suites.py:34-38](../../../src/crisol/application/evals/suites.py#L34-L38),
  [evals/bfcl.py:40](../../../src/crisol/application/evals/bfcl.py#L40),
  [evals/gsm8k.py:17](../../../src/crisol/application/evals/gsm8k.py#L17),
  [evals/ifeval.py:45](../../../src/crisol/application/evals/ifeval.py#L45)
  (a bare `"ifeval"`),
  [domain/evals.py:6,119-125](../../../src/crisol/domain/evals.py#L6),
  [cli/common.py:30-32](../../../src/crisol/entrypoints/cli/common.py#L30-L32).
- **What is wrong:** the three names appear as: the domain tuple
  `EVAL_SUITES`, the CLI enum, the keys of `SUITE_SOURCES` and again as its
  `folder` argument, a `SUITE` constant in two loaders, a literal in the third,
  and `SUITE_IFEVAL`/`SUITE_GSM8K`/`SUITE_BFCL` in the runner. `SUITE_BFCL` has
  no reader at all (`git grep -n SUITE_BFCL` shows only its definition, line 55);
  `score` falls through to bfcl instead. `score` chooses the checker by an
  `if` chain while `suites.py` already holds a per-suite table.
- **Cost of keeping:** adding a suite touches at least `domain/evals.py`,
  `cli/common.py`, a new loader and checker, `suites.py` and `runner.py`, so
  5 or 6 existing files besides the new one. A suite name typo in the
  runner falls silently into the bfcl branch.
- **Benefit of changing:** scoring becomes `SUITE_SOURCES[item.suite].score(...)`;
  the runner loses 3 constants and the chain; "add a suite" drops the runner
  from the list. A rough 20 lines fewer.
- **Churn:** `evals/runner.py` 1, `suites.py` 1.
- **Proof:** `git grep -n '"ifeval"\|"gsm8k"\|"bfcl"' -- src` shows 11 hits
  across 8 files (listed above); `git grep -n SUITE_BFCL` one hit.
- **Public surface:** no (suite names, CLI option values and CSV text stay).
- **Risk:** low. `score` has tests per suite (`test_runner.py`, evals).
  `suites.py` imports the three loaders and the runner imports the three
  checkers; moving the checker into the table means `suites.py` imports the
  checkers too, with no cycle (the checkers import only domain). Do not add
  any new port.
- **Proposed commit:** `refactor: score eval items through the suite table`
  (code-only). The domain and CLI copies are other readers' scope and stay.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### bench-evals-07: `--ctx-size` flag tuple copied 3 times, with a comment that admits it

- **Rule or principle:** 9, 3 (the comment is a boundary workaround).
- **Where:**
  [bench/runner.py:34-38](../../../src/crisol/application/bench/runner.py#L34-L38),
  [tuning/reload_check.py:15](../../../src/crisol/application/tuning/reload_check.py#L15),
  [infrastructure/registry/fields.py:25](../../../src/crisol/infrastructure/registry/fields.py#L25).
- **What is wrong:** `CTX_FLAGS = ("--ctx-size", "-c")` is the same tuple in
  three layers. The bench copy says `# Mirrors CONTEXT_FLAGS of
  infrastructure/registry/fields.py; the application layer cannot import it.`
- **Cost of keeping:** a new alias of the flag must be added in 3 places and
  nothing fails when one is missed: the bench would record `ctx=None`, the
  reload check would fail a good reload, the registry would let the flag
  through.
- **Benefit of changing:** one constant in `domain/models.py` (stdlib), 3 uses.
- **Churn:** each file 1 to 2.
- **Proof:** `git grep -n '"--ctx-size"' -- src` lists the 3 tuples plus the
  CLI option `cli/model.py:111` (a user option, not the same thing). What
  differs: the three parsers are not the same (bench reads `--ctx-size=N`,
  `-cN` and `-c N`; `reload_check.last_context` reads only the two-word
  form; the registry rejects them all). Only the constant is merged, not the
  parsers, so no behavior changes.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: one context-flag constant in domain`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (crosses application tuning and infrastructure).

### bench-evals-08: `bench/runner.py`: 4 pure helpers sit beside the class

- **Rule or principle:** 7 (first screen of a module explains it; function
  length and size), 2 (most-changed file of the area).
- **Where:**
  [bench/runner.py:62-98](../../../src/crisol/application/bench/runner.py#L62-L98)
  (`Summary`, `Entry`),
  [bench/runner.py:371-459](../../../src/crisol/application/bench/runner.py#L371-L459)
  (`summarize`, `ctx_of`, `ctx_text`, `positive_int`, `fingerprint_of`).
- **What is wrong:** 459 lines: the class is about 260 lines, and about 130
  lines are statistics, launch-command parsing and hashing that use no runner
  state. The module docstring says "run fixed prompts through one model and
  measure"; 4 of its 9 top-level names are about parsing a command line.
  Function sizes are good (largest `run` 40 lines, `_measure` 40 lines); the
  file is not messy, just two concerns.
- **Cost of keeping:** 6 commits touch this file; the ones that changed ctx or
  fingerprint parsing read past the class to reach them.
- **Benefit of changing:** the runner drops to about 300 lines and the helpers
  get a module whose name says what they do (for example
  `bench/entry.py` for `Entry`, `ctx_of`, `ctx_text`, `positive_int`,
  `fingerprint_of`). No new dependency: one more intra-package import.
- **Churn:** 6, the highest in the area.
- **Proof:** the five helpers use no `self`. The runner already imports
  them by name, so tests that import `fingerprint_of` and `Entry` from
  `crisol.application.bench.runner` (`test_runner.py:16`) keep working; a later
  tests-only commit may repoint the imports.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: move the pure bench runner helpers to their own module`
  (code-only).
- **Expected effect on execution time:** none. Benefit is in change cost
  and design.csv size.
- **Effort:** S.
- **Depends on:** bench-evals-07 (touches the same constants), otherwise none.

### bench-evals-09: CANDIDATE: `gsm8k.extract_answer` and `CHECKED_IDS` are reached only by tests

- **Rule or principle:** 6 (no use path reaches them; the user decides).
- **Where:**
  [evals/gsm8k.py:54-65](../../../src/crisol/application/evals/gsm8k.py#L54-L65),
  [evals/ifeval_checks.py:577](../../../src/crisol/application/evals/ifeval_checks.py#L577).
- **What is wrong:** `extract_answer` is a public wrapper over `_read_answer`
  that `check_gsm8k` does not call; `CHECKED_IDS` is
  `frozenset(CHECKERS)`, used by `test_ifeval_checks.py:9,574,656-657` to
  assert the 20 ids.
- **Cost of keeping:** 12 lines of API with 4 tests
  (`test_gsm8k.py:142,154,161,259`) that only keep it alive; one extra
  constant.
- **Benefit of changing:** about 13 lines fewer, and the tests would target
  `check_gsm8k`, the real entry point (`_read_answer` is already covered
  through it).
- **Churn:** 1.
- **Proof:** `git grep -n extract_answer` hits: the definition,
  `tests/unit/application/evals/test_gsm8k.py` (4 lines) and one mention in
  `docs/walkthrough/phase-6-checkpoint-b-eval.md:47,76`; no `src/` caller.
  `git grep -n CHECKED_IDS` hits: definition and the one test file. Coverage was
  not run; vulture was not run (`make review-hints` needs network on first use).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** two commits: `test: gsm8k answer reading through check_gsm8k`
  (tests-only, each removed test names the test that keeps the behavior), then
  `refactor: remove the unused extract_answer` (code-only). `CHECKED_IDS`
  could stay: the test of 20 ids is useful and the constant is one line. The
  user decides.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Considered and rejected

- **`bench/report.py` and `evals/report.py` share a skeleton** (`latest_runs`,
  `base_runs`, `find_base`, `keeps`, `sort_key`, the `{None: "", False: "0",
  True: "1"}` map at `bench/report.py:298` and `evals/report.py:338`). Two
  copies, and the key shapes differ (a bench result is one row, an eval run is
  a group of rows; `GroupKey` has 5 fields, `RunKey` 4). Principle 9: a second
  copy alone does not justify an abstraction. The id join inside `keeps` is
  covered by bench-evals-05. Revisit if a third report appears (perf and
  tuning reports belong to other readers). Also, `think_text` in
  `entrypoints/cli/bench_report.py:268` is imported by the eval report CLI
  (`bench_eval_compare.py:29`): one CLI module reaching into a sibling; named for
  the cli reader.
- **The three JSONL loaders** (`ifeval.py:28`, `gsm8k.py:33`, `bfcl.py`
  `load_bfcl_items`) each begin `lines = path.read_text(encoding="utf-8")
  .splitlines()` and filter `if line.strip()`. Two lines times three, no
  behavior beyond that; a new module for it costs more than it saves
  (principle 1).
- **`evals/ifeval_checks.py` (577 lines, 20 checkers).** One cohesive concept,
  one small function per instruction, docstring explains the port; splitting
  would only spread one table over files (principles 1 and 7). The table sits at
  the end of the file with a comment saying why, which is the correct place.
- **Empty `OLDER_HEADERS` in `evals/results_csv.py`:** kept, see
  bench-evals-01.
- **Percent literals** (`PERCENT = 100.0` in `bench/runner.py:40` and
  `evals/report.py:26`, `* 100` at `bench/report.py:241`, `evals/compare.py:255`):
  cheap constant per rule "a cheap constant used once is a local"; not merged.
- **Boundaries:** no import-linter break found. `evals/runner.py:46` hint text
  mentions `--jinja` (server flag) and `bench/report.py` docstring names
  `crisol bench`; both are text in a detail column or a comment, not CLI wording
  that the application depends on. Hubs: fan-in of `bench/runner.py` is
  `perf_probes.py`, `cli/bench.py`; of `evals/compare.py`, `evals/report.py`,
  `tuning/confirm.py`, 3 CLI modules; `evals/suites.py` is read by
  `tuning/guard_items.py` and 2 CLI modules. None is a hub; no cycles in the
  area (checked by reading every import).
