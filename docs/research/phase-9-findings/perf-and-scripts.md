# Perf and scripts findings

Scope read in full: `src/crisol/application/perf/**`,
`src/crisol/infrastructure/perf/**`, `src/crisol/domain/perf.py`,
`src/crisol/entrypoints/cli/perf*.py`, `scripts/perf_tooling.py` and
`scripts/mutate_progress.py`, plus their tests where a finding needs them.
Method: [../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md).

Churn note: this branch has one squashed history for the perf files (each
file is touched by 1 commit; `results_csv.py` by 4), so churn does not rank
anything here. Ranking is by size of the duplicated or dead block and by
files touched per change.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| perf-01 | Tests of the unused markdown comparison renderer | 6, 4 | no | low | S | test: drop tests of the unused comparison renderer |
| perf-02 | `render_comparison` and its helpers have no caller in `src/` | 5, 6 | no | low | S | refactor: remove the unused markdown comparison renderer |
| perf-03 | `docs/runtime.md` describes verdict wording the command does not print | 9 | yes (docs text) | low | S | docs: match perf compare wording to the command |
| perf-04 | The ratio arithmetic is written three times (four before perf-02) | 9 | no | low | S | refactor: one ratio helper for the perf tables |
| perf-05 | The "rows of a commit by sha prefix" filter is written four times | 9 | no | low | S | refactor: one function for rows of a commit |
| perf-06 | A short sha that matches two commits silently merges their rows | 12, 2 | yes (new error) | medium | S | fix: refuse an ambiguous sha prefix (needs the user) |
| perf-07 | Tests of the unwired package duration probe | 6, 4 | no | low | S | test: drop tests of the unwired duration probe |
| perf-08 | `probe_durations`, `OutputRunner` and the duration parser are unwired (about 180 lines) | 5, 6, 9 | no | low | S | refactor: remove the unwired duration probe from profile.py |
| perf-09 | `Comparison` and `ProbeChange` are the same record in two layers | 9, 2 | no | medium | M | refactor: print Comparison directly in perf compare |
| perf-10 | The run notice says "1 probes" and pins it in a test | 7 | yes (command text) | low | S | fix: singular in the perf run notice (needs the user) |
| perf-11 | The stack notice keys on probe-name strings in the entrypoint | 3, 2 | no | low | S | refactor: carry the notice text on the probe |
| perf-12 | `migrate_header` is written three times in three CSV modules | 9 | no (headers unchanged) | medium | M | refactor: one header migration for the CSV files |
| perf-13 | `mutate_progress.py` ignores `CRISOL_PERF_DIR` | 9 | yes (env var) | low | S | fix: mutate_progress log follows CRISOL_PERF_DIR |
| perf-14 | Two different functions are both called `speed_summary` | 7 | no | low | S | refactor: rename the pair-row helper in perf_probes |

## What must stay duplicated in `scripts/perf_tooling.py`

The script is standard library only and runs as `python3 scripts/perf_tooling.py`
from `make perf-tooling` (Makefile:82). It must not import `crisol`: it runs
outside the uv environment and has to time old commits too. Two things
legitimately exist in both worlds, because both write the same file:

1. The `perf.csv` header (`COLUMNS`, script line 33; `perf_csv.COLUMNS`). The
   header is the schema of one file with two writers. Guarded by
   `test_columns_equal_the_package_columns_by_source_text`
   ([test_perf_tooling.py:694](../../../tests/unit/scripts/test_perf_tooling.py#L694)).
2. The `machine` text format (`machine_text`, script line 709, versus
   `describe_machine` in
   [perf_store.py:149](../../../src/crisol/application/perf/perf_store.py#L149)),
   so rows of both writers compare on the same machine string. Guarded by
   `test_machine_text_matches_the_package_format` (test line 721).

Also stays, because the script owns it alone: the CSV append/upgrade
(`append_rows`, `upgraded_rows`), the subprocess runner and the CI/mutate
timing. It cannot call the package's `append_cells`/`migrate_header`.

What is NOT a needed duplicate: `parse_durations`, `single_row`, the row
names `tooling.suite.*`/`tooling.test.*` and the exit-status rule (script
lines 345-417). Their twin in the package (`probe_durations` and friends,
perf-08) has no production caller; it exists only as the oracle of the parity
tests at test lines 780 and 828. That is a dead copy kept alive by its own
parity test, not a duplicate that must change together (see perf-07,
perf-08).

Not worth merging (rule rejected with reason, principle 1): the two scripts
share a small subprocess runner and a CSV append idea
(`perf_tooling.py:646`, `mutate_progress.py:307`/`:271`), but that is two
copies, they differ (capture versus streaming), and each must stay a single
stdlib file. Splitting the 794-line `perf_tooling.py` into sibling modules
would break the tests that load it by path (`spec_from_file_location`,
test line 51) and the one-file `python3 scripts/...` use; the cost is higher
than the gain.

## Findings

### perf-01: Tests of the unused markdown comparison renderer

- **Rule or principle:** 6 (code no use path reaches), 4 (tests-only commit
  first).
- **Where:**
  [test_compare.py:172](../../../tests/unit/application/perf/test_compare.py#L172),
  [:268](../../../tests/unit/application/perf/test_compare.py#L268),
  [:286](../../../tests/unit/application/perf/test_compare.py#L286),
  [:305](../../../tests/unit/application/perf/test_compare.py#L305),
  [:315](../../../tests/unit/application/perf/test_compare.py#L315),
  [:334](../../../tests/unit/application/perf/test_compare.py#L334),
  [:424](../../../tests/unit/application/perf/test_compare.py#L424), and the
  `ratio_text` test at line 360.
- **What is wrong:** the file has 24 tests over 429 lines; those listed call
  `render_comparison`/`ratio_text` of
  [compare.py:170-231](../../../src/crisol/application/perf/compare.py#L170-L231),
  which the product never calls (perf-02). They keep the dead code alive.
- **Cost of keeping:** each test is read and run for code that does not
  ship; they also pin the wording that perf-03 shows disagrees with the
  command.
- **Benefit of changing:** about 150 fewer test lines (7 tests plus
  helpers), faster fast suite by a few ms. Soft metric only.
- **Churn:** 1 commit (squashed history).
- **Proof:** see perf-02. Each removed test names the test that keeps the
  behavior: the verdict and range tests of `compare_commits` stay (they cover
  `verdict_of`, `has_range`, `ranges_overlap`, which the product uses via
  `compare_summaries`); the table text has no live twin, so its tests go with
  it. `src/` stays byte-identical in this commit; mutation survivors of
  `compare.py` may not grow (the dead lines become uncovered, they are
  removed in perf-02).
- **Public surface:** no.
- **Risk:** low: tests of unreachable code.
- **Proposed commit:** `test: drop tests of the unused comparison renderer`
  (tests-only).
- **Expected effect on execution time:** none measurable (`tooling.suite.fast`
  a few ms down).
- **Effort:** S.
- **Depends on:** none (user approves perf-02 first).

### perf-02: `render_comparison` and its helpers have no caller in `src/`

- **Rule or principle:** 5 and 6; CLAUDE.md "lean".
- **Where:**
  [compare.py:170-231](../../../src/crisol/application/perf/compare.py#L170-L231)
  (`render_comparison`, `render_line`, `side_text`, `ratio_text`) and the
  constants `NO_ROWS`, `HEADER`
  ([:26-31](../../../src/crisol/application/perf/compare.py#L26-L31)).
- **What is wrong:** the command prints through its own rich table in
  [perf_compare.py:105-204](../../../src/crisol/entrypoints/cli/perf_compare.py#L105-L204)
  (`print_group`, `change_cells`, `figure_text`, `ratio_text`,
  `verdict_text`). The application layer holds a second, markdown table of
  the same data. They differ: `{x:.3f}` versus `{x:g}`, `1.50x` versus
  `x2.00`, `B above A`/`ranges overlap` versus `changed`/`within the range`,
  `only in A` versus `only in <sha>`.
- **Cost of keeping:** about 62 lines of code plus the tests of perf-01; two
  places to edit for one change of the table (principle 9, copies that must
  change together); the docs describe the unused copy (perf-03).
- **Benefit of changing:** about 62 `src/` lines and, with perf-01, about 150
  test lines. Files: none removed. One fewer `ratio_text` (4 to 3).
- **Churn:** 1 commit.
- **Proof:** `git grep -n "render_comparison"` over the repo: hits only in
  `compare.py:170` (definition) and `tests/unit/application/perf/test_compare.py`
  (lines 172, 268, 286, 305, 315, 334, 424); no hit in `src/`, `docs/` as
  code, `config/`, `deploy/` or `Makefile`. `git grep -n "side_text\|render_line"`
  over `src`: only `compare.py`. String use: the verdict strings `"B above A"`,
  `"ranges overlap"` are used as text by `CHANGED_VERDICTS` in
  [perf_tools.py:61](../../../src/crisol/entrypoints/cli/perf_tools.py#L61)
  and by `docs/runtime.md:1011` (see perf-03), so the `ABOVE`, `BELOW`,
  `OVERLAP` constants stay; only the renderer goes. Coverage hint is not
  needed: the fast tests reach it, but only through perf-01's tests.
- **Public surface:** no (not reachable from any command).
- **Risk:** low.
- **Proposed commit:** `refactor: remove the unused markdown comparison
  renderer` (code-only, existing tests minus perf-01 pass).
- **Expected effect on execution time:** none measurable; import of `crisol`
  drops by a few lines.
- **Effort:** S.
- **Depends on:** perf-01.

### perf-03: `docs/runtime.md` describes wording the command does not print

- **Rule or principle:** 9 (docs count as duplicates), CLAUDE.md docs
  audit.
- **Where:** [runtime.md:1009-1014](../../runtime.md#L1009-L1014) versus
  [perf_compare.py:182-204](../../../src/crisol/entrypoints/cli/perf_compare.py#L182-L204).
- **What is wrong:** the doc says an overlapping bigger median "reads
  'ranges overlap'" and that "only in A" or "only in B" appears. The command
  prints `within the range` and `only in <the sha you typed>`. The doc
  describes the dead renderer of perf-02.
- **Cost of keeping:** a reader looks for a string the tool never prints.
- **Benefit of changing:** the doc matches the code; no code changes.
- **Churn:** 1 commit.
- **Proof:** `git grep -n "within the range"` hits only
  `perf_compare.py:204` in `src`; `git grep -n "ranges overlap" -- docs src`
  hits `compare.py:23`, `runtime.md:1011` and unrelated bench text.
- **Public surface:** yes, documentation text of a command; changelog line
  not needed for a doc fix, the user reads it at the gate.
- **Risk:** low.
- **Proposed commit:** `docs: match perf compare wording to the command`
  (docs-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (the choice of which wording is right is the user's;
  proposed: the command's, since it is what runs).

### perf-04: The ratio arithmetic is written three times

- **Rule or principle:** 9 (merge at the third occurrence).
- **Where:**
  [compare.py:220](../../../src/crisol/application/perf/compare.py#L220)
  (goes with perf-02),
  [report.py:267](../../../src/crisol/application/perf/report.py#L267),
  [perf_compare.py:172](../../../src/crisol/entrypoints/cli/perf_compare.py#L172),
  [perf_report.py:194](../../../src/crisol/entrypoints/cli/perf_report.py#L194).
- **What is wrong:** each does "None or zero baseline gives a dash, else
  `median / baseline` to two decimals": `report.py` and `compare.py` write
  `1.50x` (guard `<= 0`); the two CLI copies write `x2.00` (guard `not x`).
  Same name, four signatures.
- **Cost of keeping:** a change to the zero rule (for example a baseline
  below some epsilon) is four edits; the guards already differ (`<= 0` versus
  falsy).
- **Benefit of changing:** after perf-02, three copies reduce to one
  `ratio(median, baseline) -> float | None` in `application/perf/stats.py`
  (pure, already imported by neighbours) and three one-line formatters that
  keep their wording. About 15 lines fewer and one place for the rule.
- **Churn:** 1 commit per file.
- **Proof:** `git grep -n "def ratio_text"` over `src`: the four hits above.
  Side by side: `report.py:279-280` `base.summary.median_s <= 0` ->
  `f"{a / b:.2f}x"`; `perf_report.py:204` `not baseline` ->
  `f"x{a / b:.2f}"`; `perf_compare.py:184` `not before.median_s` ->
  `f"x{...:.2f}"`.
- **Public surface:** no, provided the two text forms (`1.50x` in
  `docs/perf-baseline.md` output, `x2.00` on screen) are kept as they are.
  Unifying them is a public change and is NOT proposed.
- **Risk:** low (tests exist for each: `test_compare.py:360`, the report and
  CLI tests).
- **Proposed commit:** `refactor: one ratio helper for the perf tables`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** perf-02 (so the merge is of three, not four).

### perf-05: The "rows of a commit by sha prefix" filter is written four times

- **Rule or principle:** 9.
- **Where:**
  [compare.py:92](../../../src/crisol/application/perf/compare.py#L92) (`rows_of`),
  [perf_store.py:102](../../../src/crisol/application/perf/perf_store.py#L102) (`rows_of_run`),
  [report.py:75](../../../src/crisol/application/perf/report.py#L75) (inline in
  `render_baseline_doc`),
  [profile_csv.py:205](../../../src/crisol/application/perf/profile_csv.py#L205)
  (inline in `select_run`).
- **What is wrong:** all four are `[r for r in rows if sha and
  r.git_sha.startswith(sha)]`. The empty-sha guard exists in each.
- **Cost of keeping:** perf-06 (ambiguity) would have to be fixed in four
  places; the next change to what "a commit" means is four edits.
- **Benefit of changing:** one function; about 10 lines fewer; makes perf-06
  a one-place fix.
- **Churn:** 1 commit per file.
- **Proof:** `git grep -n "git_sha.startswith\|\.startswith(sha"` over
  `src/crisol/application/perf` shows the four lines above and no other.
  Both row types (`PerfRow`, `ProfileCsvRow`) have `git_sha: str`
  (`perf_csv.py:88`, `profile_csv.py:73`), so one function typed over a small
  `Protocol` with `git_sha` or over the sha strings works without a new port.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: one function for the rows of a commit`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### perf-06: A short sha that matches two commits silently merges their rows

- **Rule or principle:** 12 does not apply; principle 2 (robustness) and
  the method's "Behavior changes of any kind" out-of-scope rule. Marked for
  the user's decision, not for the refactor stage.
- **Where:** the four filters of perf-05, for example
  [compare.py:92](../../../src/crisol/application/perf/compare.py#L92).
- **What is wrong:** the stored sha is the full `git rev-parse HEAD`
  ([system.py:163](../../../src/crisol/infrastructure/perf/system.py#L163)),
  the user types a prefix, and every row whose sha starts with it is kept.
  Two commits that share the prefix (or a one-character prefix) are read as
  one run: `latest_rows` then keeps, per probe, the latest row of either
  commit, and `compare` or `report` shows a mix with no warning.
- **Cost of keeping:** a wrong comparison that looks right; the tool's whole
  purpose is a trustworthy before/after number.
- **Benefit of changing:** an ambiguous prefix gives an error naming the two
  full shas.
- **Churn:** 1 commit per file.
- **Proof:** read, not run: `rows_of` (compare.py:84-92) returns every row
  with the prefix, and `latest_rows` (report.py) keys by `(group, probe)`
  only. `git grep -n "ambiguous"` over `src/crisol/application/perf` and
  `entrypoints/cli/perf*.py`: no hits.
- **Public surface:** yes: a new error where there was output.
- **Risk:** medium (behavior change; the plan forbids it in Phase 9). Propose
  to defer to the backlog with a test that pins today's behavior first.
- **Proposed commit:** `fix: refuse an ambiguous sha prefix in perf
  commands` (code-only after a characterization-test commit).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** perf-05.

### perf-07: Tests of the unwired package duration probe

- **Rule or principle:** 6, 4.
- **Where:**
  [test_profile_tests.py](../../../tests/unit/application/perf/test_profile_tests.py)
  (291 lines, 18 tests) and the two parity tests
  [test_perf_tooling.py:780](../../../tests/unit/scripts/test_perf_tooling.py#L780),
  [:828](../../../tests/unit/scripts/test_perf_tooling.py#L828).
- **What is wrong:** the 18 tests exercise `parse_durations` and
  `probe_durations`, which nothing ships (perf-08). The two parity tests make
  the script copy compare itself with the dead package copy.
- **Cost of keeping:** 291 test lines of dead coverage and two tests that
  need the package copy to exist.
- **Benefit of changing:** about 290 test lines fewer. The script keeps its
  own tests of `parse_durations`/`time_tests`
  (`test_perf_tooling.py:780-850` region) as the live ones; the parity tests
  would be replaced by a literal-sample assert in the script tests, so the
  behavior is still pinned.
- **Churn:** 1 commit.
- **Proof:** see perf-08.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: drop tests of the unwired duration probe`
  (tests-only; each removed test names the script test that keeps the
  behavior).
- **Expected effect on execution time:** none measurable.
- **Effort:** S.
- **Depends on:** the user's decision in perf-08.

### perf-08: `probe_durations`, `OutputRunner` and the duration parser are unwired

- **Rule or principle:** 5, 6 (deferred work is marked, not removed:
  see below), 9.
- **Where:**
  [profile.py:28-36](../../../src/crisol/application/perf/profile.py#L28-L36)
  (`DURATION_LINE`, `SUMMARY_LINE`),
  [:71-136](../../../src/crisol/application/perf/profile.py#L71-L136)
  (`OutputResult`, `OutputRunner`, `SlowTest`, `DurationsReport`),
  [:322-427](../../../src/crisol/application/perf/profile.py#L322-L427)
  (`probe_durations`, `exit_status`, `single_row`, `parse_durations`,
  `read_summary`).
- **What is wrong:** the docstring says so itself: "`probe_durations` and
  `parse_durations` that use it are not wired into any command yet"
  ([profile.py:93](../../../src/crisol/application/perf/profile.py#L93)).
  `profile.py` is 427 lines and mixes two jobs: cProfile tables and a pytest
  output reader. The reader's live twin is in `scripts/perf_tooling.py`
  (`parse_durations`:393, `time_tests`:345).
- **Cost of keeping:** about 180 `src/` lines (42 percent of the file), 291
  test lines (perf-07), and a name clash: `OutputRunner` here is a Protocol,
  `OutputRunner` in
  [ui.py:33](../../../src/crisol/application/ui.py#L33) is a `Callable` alias
  (principle 7).
- **Benefit of changing:** `profile.py` falls to about 245 lines and has one
  job; one fewer duplicated parser (the script owns it); ADR-0036 line 37
  needs one word less.
- **Churn:** 1 commit.
- **Proof:** `git grep -n "probe_durations\|OutputRunner\|OutputResult"`:
  `profile.py`, `docs/adr/0036-performance-measurement.md:37`,
  `docs/walkthrough/phase-10-performance-measurement.md:71`,
  `scripts/perf_tooling.py:349` (a comment), `tests/unit/application/perf/test_profile_tests.py`,
  `application/ui.py:33` (unrelated alias); no hit in `bootstrap.py`, any
  `entrypoints/`, `config/`, `Makefile`. String search for
  `tooling.suite`/`tooling.test` finds the script and its tests only.
  `parse_durations` is also imported by `test_perf_tooling.py:25` (the
  parity oracle). Phase 8 (the server) does not use it.
- **Public surface:** no.
- **Risk:** low. The user decides: remove (proposed), or wire it into a
  command (a feature, outside Phase 9).
- **Proposed commit:** `refactor: remove the unwired duration probe from
  profile.py` (code-only; ADR-0036 and the walkthrough line change in a
  `docs:` commit).
- **Expected effect on execution time:** none measurable on a probe; a few
  lines less to import.
- **Effort:** S.
- **Depends on:** perf-07.

### perf-09: `Comparison` and `ProbeChange` are the same record in two layers

- **Rule or principle:** 9 (copies that always change together), 2 (files
  per change), 3 (the entrypoint may use application types).
- **Where:**
  [compare.py:34-50](../../../src/crisol/application/perf/compare.py#L34-L50)
  (`Comparison`),
  [perf_compare.py:30-50](../../../src/crisol/entrypoints/cli/perf_compare.py#L30-L50)
  (`ProbeChange`, `PerfCompareTools`),
  [perf_tools.py:61](../../../src/crisol/entrypoints/cli/perf_tools.py#L61),
  [:132-170](../../../src/crisol/entrypoints/cli/perf_tools.py#L132-L170)
  (`CHANGED_VERDICTS`, `compare_changes`, `to_change`).
- **What is wrong:** `Comparison(group, probe, a, b, verdict)` is turned into
  `ProbeChange(probe, group, before, after, changed, comparable)` by testing
  the verdict string (`item.verdict in CHANGED_VERDICTS`,
  `item.verdict != NOT_COMPARABLE`) and then `verdict_text` turns the booleans
  back into words. `PerfCompareTools` is a dataclass of one callable.
- **Cost of keeping:** a new verdict touches `compare.py`, `perf_tools.py`
  (the set) and `perf_compare.py` (the words): 3 files for one idea
  (principle 2). The string round trip hides the mapping.
- **Benefit of changing:** `perf_compare.py` reads `Comparison` directly and
  maps verdict constants to words; deletes `ProbeChange`, `to_change`,
  `CHANGED_VERDICTS`, `compare_changes` and `PerfCompareTools` (about 55
  lines) and one conversion. Wording stays identical.
- **Churn:** 1 commit per file.
- **Proof:** `git grep -n "ProbeChange\|PerfCompareTools\|CHANGED_VERDICTS"`
  over `src`: only `perf_compare.py` and `perf_tools.py`. In tests, the
  entrypoint tests build `ProbeChange` by hand, so they change: this is a
  code commit followed by a tests commit, which breaks "code-only passes
  untouched". Hence proposed as two steps and flagged medium.
- **Public surface:** no (output text kept).
- **Risk:** medium: many tests build `ProbeChange`.
- **Proposed commit:** `refactor: print Comparison directly in perf compare`
  (code, then a tests-only follow-up to the new input type; the user may
  prefer to drop it, the gain is real but modest).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** perf-02 (so `compare.py` is already small).

### perf-10: The run notice says "1 probes" and a test pins it

- **Rule or principle:** 7.
- **Where:**
  [perf_run.py:177-180](../../../src/crisol/entrypoints/cli/perf_run.py#L177-L180);
  test at
  [test_perf_run.py:649](../../../tests/unit/entrypoints/cli/test_perf_run.py#L649).
- **What is wrong:** `f"This will time {len(probes)} probes{each}, ..."`; one
  probe reads "This will time 1 probes, less than a minute. It does not use
  the GPU." (the test pins exactly this string). Likewise `{repeats} runs
  each` with `1`. `length_text` (same file) already handles the singular for
  minutes.
- **Cost of keeping:** a visible grammar slip in the first sentence the user
  sees.
- **Benefit of changing:** correct text; two lines.
- **Churn:** 1 commit.
- **Proof:** the test string at line 649 contains "1 probes".
- **Public surface:** yes: text shown before the confirmation question.
- **Risk:** low.
- **Proposed commit:** `fix: singular in the perf run notice` (code and one
  test line change together: a fix, not a refactor, so it needs the user's
  say and a changelog line).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### perf-11: The stack notice keys on probe-name strings in the entrypoint

- **Rule or principle:** 3 (application knowledge in the CLI), 2.
- **Where:**
  [perf_run.py:209-232](../../../src/crisol/entrypoints/cli/perf_run.py#L209-L232)
  (`stack_notice`), probe constants in
  [perf_catalog.py:26-31](../../../src/crisol/application/perf/perf_catalog.py#L26-L31).
- **What is wrong:** `"cli.doctor_deep"`, `"cli.ui_start"`,
  `"cli.model_apply"` are strings matched against the names of the probes
  the catalog defines; a renamed probe silently loses its warning. The
  warning about what a probe does to the machine (starts Open WebUI, rewrites
  the config, loads a model) is probe knowledge, held in the entrypoint.
  Adding a probe with a side effect means editing the catalog and the CLI.
- **Cost of keeping:** 2 files per side-effecting probe; a silent miss on a
  rename (no test links the names).
- **Benefit of changing:** the warning travels with `PerfProbe` (an optional
  `warns: str = ""` field in
  [domain/perf.py:12-30](../../../src/crisol/domain/perf.py#L12-L30));
  `stack_notice` joins the non-empty ones. About 10 lines fewer in the CLI,
  1 file per new probe.
- **Churn:** 1 commit per file.
- **Proof:** `git grep -n "cli.doctor_deep\|cli.ui_start\|cli.model_apply"
  -- src`: catalog (definition) and `perf_run.py:219-224` (string use).
  Text pinned by `test_perf_run_texts.py`, so wording must not change.
- **Public surface:** no if the wording is byte-identical (the test pins it).
- **Risk:** low; adds a defaulted field to a frozen dataclass, no port.
- **Proposed commit:** `refactor: carry the notice text on the probe`
  (code-only; existing text tests pass untouched).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### perf-12: `migrate_header` is written three times in three CSV modules

- **Rule or principle:** 9 (third occurrence).
- **Where:**
  [perf_csv.py:149-179](../../../src/crisol/application/perf/perf_csv.py#L149-L179),
  [bench/results_csv.py:110-135](../../../src/crisol/application/bench/results_csv.py#L110-L135),
  [evals/results_csv.py:125-152](../../../src/crisol/application/evals/results_csv.py#L125-L152).
  `profile_csv.py` already reuses perf's `append_cells`
  ([profile_csv.py:79](../../../src/crisol/application/perf/profile_csv.py#L79)).
- **What is wrong:** the same 15 lines: read rows, compare header, refuse an
  unknown one, pad older rows, rewrite through the `Rewrite` callable. The
  only differences: the error type (`PerfCsvError`, `BenchCsvError`,
  `EvalCsvError`), and the known-older test (`columns[:len(header)]` in perf
  versus `header in OLDER_HEADERS` in the other two). `is_new` plus
  `mkdir` and append is also repeated in perf and bench.
  `tuning/store.py` and `tuning/samples.py` write CSV too and were not
  compared (outside this reader's area).
- **Cost of keeping:** a fix to the migration (say, a trailing-newline bug)
  is three edits; one already differs in how it knows older headers.
- **Benefit of changing:** one helper (for example
  `application/csv_header.py`: `migrate_header(path, columns, is_older,
  error, rewrite)`), about 30 lines fewer, CSV headers byte-identical.
  Cross-area: another reader owns bench and evals; the owner of the helper
  must be named before stage 2.
- **Churn:** `results_csv.py` (bench) 4 commits; perf 1.
- **Proof:** `git grep -n "def migrate_header"` over `src`: three hits;
  side by side the bodies match line for line apart from the points above.
  Existing tests pin the upgrade (`test_perf_tooling.py` also tests the
  header upgrade of the script, which stays separate: see the section on what
  stays duplicated).
- **Public surface:** no (CSV headers and rewrite output unchanged; the
  `\r\n` line terminator must be kept).
- **Risk:** medium: three modules, I/O format; the existing round-trip tests
  must stay.
- **Proposed commit:** `refactor: one header migration for the CSV files`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none (coordinate with the readers of bench and evals).

### perf-13: `mutate_progress.py` ignores `CRISOL_PERF_DIR`

- **Rule or principle:** 9 (two scripts, one folder rule), docs say one
  folder.
- **Where:**
  [mutate_progress.py:35](../../../scripts/mutate_progress.py#L35) versus
  [perf_tooling.py:74-179](../../../scripts/perf_tooling.py#L74-L179)
  (`default_csv`).
- **What is wrong:** `perf_tooling.py` honors `CRISOL_PERF_DIR`;
  `mutate_progress.py` hard-codes `Path.home() / ".local/share/crisol/perf"`
  and only `--log` moves it. `docs/runtime.md:958` says the variable moves
  the folder. The Makefile comment (line 42-43) repeats the fixed path.
- **Cost of keeping:** a user who sets the variable finds the timing log in
  the old place.
- **Benefit of changing:** 3 lines; one folder rule for both scripts.
- **Churn:** 1 commit.
- **Proof:** `git grep -n "CRISOL_PERF_DIR" -- scripts` hits only
  `perf_tooling.py`.
- **Public surface:** yes (an environment variable now applies to a second
  command).
- **Risk:** low.
- **Proposed commit:** `fix: mutate_progress log follows CRISOL_PERF_DIR`
  (needs the user: behavior change; changelog line).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### perf-14: Two different functions are both called `speed_summary`

- **Rule or principle:** 7.
- **Where:**
  [stack_probes.py:222](../../../src/crisol/application/perf/stack_probes.py#L222)
  (`speed_summary(result)`: the tokens-per-second row of a bench result) and
  [perf_probes.py:313](../../../src/crisol/application/perf/perf_probes.py#L313)
  (`speed_summary(parts, pending, runs)`: run the bench and stash the second
  row).
- **What is wrong:** same name, different job and signature, in two sibling
  modules; `perf_probes.py` imports `probe_speeds` from `stack_probes` but not
  this one, so a future import of both shadows one. `swap_summary` and
  `vram_summary` are the same pair-row pattern under a clear name.
- **Cost of keeping:** a grep for `speed_summary` returns both; a wrong
  import type-checks only by luck of different signatures.
- **Benefit of changing:** rename the `perf_probes.py` one to
  `speed_pair_summary` (3 lines: definition and the call at line 232).
- **Churn:** 1 commit.
- **Proof:** `git grep -n "speed_summary"` over `src`: stack_probes.py:204,
  :222; perf_probes.py:232, :313. Tests reference the one in
  `stack_probes.py` only if the unit tests do; no test calls the
  `perf_probes` one directly (private).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: rename the pair-row speed helper in
  perf_probes` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Read and found fine

Size and nesting: no function in the area is over 26 body lines (longest:
`vram_summary` 26, `assemble_perf_tools` 24, `build_row` 23). The domain
file `domain/perf.py` is stdlib only. No perf module is imported by more than
a few siblings; `perf_csv` is the one hub (the readers and writers of both
CSV files import it), which is right for a schema owner. Largest files:
`perf_tooling.py` 794 lines (rejected split, see above), `cli_probes.py` 480,
`profile.py` 427 (perf-08 cuts it), `stack_probes.py` 389, `perf_probes.py`
395.
