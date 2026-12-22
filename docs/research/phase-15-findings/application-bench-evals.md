# Application bench and evals findings (Phase 15)

Slice: `application-bench-evals`. Scope: `src/crisol/application/bench/` (3
files, 1,051 lines, unchanged since v0.9.0) and `src/crisol/application/evals/`
(9 files plus `__init__`, about 3,100 lines; 8 files changed since v0.9.0,
+905/-47). Read in full: `evals/runner.py`, `compare.py`, `report.py`,
`auto.py`, `sample.py`, `suites.py`, the diffs of `bfcl.py` and
`results_csv.py`; the bench files were checked for the leftovers of Phase 9
only. Method: [../phase-9-method.md](../phase-9-method.md). Tests were read
only as evidence.

Churn since v0.9.0 (commits touching the file): `evals/runner.py` 4,
`evals/compare.py` 2, `auto.py` 2, `bfcl.py`, `report.py`, `results_csv.py`,
`sample.py`, `suites.py` 1 each. Whole history: `runner.py` 6, `compare.py` 3.

Tool hints: `make review-hints` (vulture at 80 percent) names nothing in this
area. Coverage of the fast suite for the area shows one line pair,
`gsm8k.py:121-122` (the non-whole-number branch, already known from Phase 9,
not repeated here). The growth is therefore well covered; what is left is
shape, naming and a few missing tests.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| bench-evals-01 | `compare.py` outgrew its purpose: statistics plus the `--against` reference and early stop (531 lines) | 7, 1 | no | low | S | refactor: move the reference and early-stop code out of compare (code-only) |
| bench-evals-02 | The reference lookup takes the same 5 values three times; the `args` tuple and the `against`/`against_builds` pair hide one object | 1 (group values), 9 | no | low | M | refactor: one Reference object for `--against` (code-only) |
| bench-evals-03 | `runner.py` (705 lines) holds scoring and reuse beside the class; `report.py` imports the runner for one string | 7, 8 | no | low | M | refactor: move scoring and reuse helpers out of the eval runner (code-only) |
| bench-evals-04 | The run key is a 5-tuple read by position in 3 files (`key[3]`, `key[4]`) | 7, 2 | no | low | S | refactor: name the fields of the eval run key (code-only) |
| bench-evals-05 | Model id split and join written inline in 7 places while `join_id` exists | 9, 2 | no | low | S | refactor: use one split and one join for model ids (code-only) |
| bench-evals-06 | Run modes are string literals in 5 places; `quick-stopped` lives apart from `RUN_MODES` | 9, 2 | no | low | S | refactor: name the run modes once (code-only) |
| bench-evals-07 | `ReferenceBuildError` and the reference errors speak CLI wording (`--against`, `--quick`) in application code | 3 | yes (error text, if reworded) | low | S | refactor: say CLI flags only in the entrypoint (code-only) |
| bench-evals-08 | No test for `--against` with several models, with `--presets`, or with `-m auto` | 4 | no | low | S | test: cover --against with several models, presets and auto (tests-only) |

Considered and rejected are listed at the end.

### bench-evals-01: `compare.py` outgrew its purpose

- **Rule or principle:** 7 (the first screen of a module explains it), 1
  (module docstring is a rule of the file: it must be true).
- **Where:**
  [compare.py:1-9](../../../src/crisol/application/evals/compare.py#L1-L9)
  (docstring),
  [compare.py:104-178](../../../src/crisol/application/evals/compare.py#L104-L178)
  (`ReferenceBuildError`, `EarlyVerdict`, `EarlyStop`),
  [compare.py:340-531](../../../src/crisol/application/evals/compare.py#L340-L531)
  (`early_verdict`, `decision_text`, `reference_scores`, `reference_builds`,
  `check_reference_build`, `_last_rows`, `_checked_score`).
- **What is wrong:** the docstring says "Pass rates and the paired comparison
  of two eval runs. Pure functions over `EvalResult` lists". Since v0.9.0 the
  file also holds the ADR-0040 `--against` machinery: a stateful class
  (`EarlyStop`, not a pure function), reference lookup in stored rows, and the
  build check. That is about 250 of 531 lines (47 percent). Nothing in the
  statistics half (`pass_rate`, `compare_paired`, `sign_test_p`,
  `summary_line`) uses the reference half, and the reference half uses only
  `Counter`, `EvalResult` and `PRESET_SEPARATOR`.
- **Cost of keeping:** a reader looking for the sign test scrolls past the
  reference code; a reader looking for `--against` opens a file named after
  statistics. `report.py` imports `STOPPED_MODE` from here only to compare a
  mode string.
- **Benefit of changing:** two files of about 280 and 250 lines, each with a
  true first paragraph; `compare.py` returns to "stdlib only, pure".
- **Churn:** `compare.py` 3 commits in all, 2 since v0.9.0 (both added to the
  reference half).
- **Proof:** sameness of purpose, by import: `git grep -n "reference_scores\|
  reference_builds\|check_reference_build\|EarlyStop\|STOPPED_MODE" -- src`
  gives `entrypoints/cli/bench_eval.py:26-29`, `evals/runner.py:23-27,292`,
  `evals/report.py:21`; `git grep -n "pass_rate\|compare_paired\|summary_line"
  -- src` gives `report.py`, `entrypoints/cli/bench_eval_compare.py`. The two
  sets of callers share only `bench_eval.py`.
- **Public surface:** no (module move; imports in 3 callers change).
- **Risk:** low; tests import by module path (`tests/unit/application/evals/
  test_early_stop.py:12-20`) and would need their import lines updated in a
  separate tests-only commit, or the move keeps a re-export for one commit.
- **Proposed commit:** `refactor: move the reference and early-stop code out
  of compare` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (do before bench-evals-02).

### bench-evals-02: One Reference object instead of a 5-value group and an `args` tuple

- **Rule or principle:** CLAUDE.md "group related values in one tuple (or a
  typed object) when they are used together"; 9.
- **Where:**
  [compare.py:381-440](../../../src/crisol/application/evals/compare.py#L381-L440)
  (`reference_scores`, `reference_builds`, `_last_rows`),
  [runner.py:104-108](../../../src/crisol/application/evals/runner.py#L104-L108),
  [runner.py:146-147](../../../src/crisol/application/evals/runner.py#L146-L147),
  [runner.py:287-292](../../../src/crisol/application/evals/runner.py#L287-L292),
  [bench_eval.py:396-408](../../../src/crisol/entrypoints/cli/bench_eval.py#L396-L408),
  [bench_eval.py:477-488](../../../src/crisol/entrypoints/cli/bench_eval.py#L477-L488).
- **What is wrong:** `reference_scores`, `reference_builds` and `_last_rows`
  take the same five parameters `(rows, model_id, think, wanted, mode)` and
  repeat the same 5 `:param` lines three times; the two public ones both call
  `_last_rows`, so the stored rows are filtered twice per run. The caller
  hides the repetition behind `args = (reference, run.think, run.hashes(),
  run.mode)` and `reference_scores(rows, *args), reference_builds(rows,
  *args)` (the known low: it confirms). On the way in, `against` and
  `against_builds` are two constructor arguments of `EvalRunner` that are only
  meaningful together (`runner.py:288-289` reads `_against_builds` only when
  `_against` is set) and the caller writes `scores, builds = against or
  (None, frozenset())` to feed them. With `against` set and `against_builds`
  left at its default `frozenset()`, `check_reference_build` raises with an
  empty build list ("the reference ran on build , this server is ..."), a
  state the constructor allows.
- **Cost of keeping:** a new criterion for the reference (for example the
  preset hash) is added to 3 signatures, 3 docstrings, the `args` tuple and
  the call site; `EvalRunner.__init__` has 10 parameters.
- **Benefit of changing:** one function `reference_for(rows, key)` returning a
  small frozen `Reference(scores, builds)`, one constructor argument
  `reference: Reference | None`, no `args`, no impossible state; about 25
  fewer lines and one pass over the rows.
- **Churn:** `compare.py` 3, `runner.py` 6, `bench_eval.py` is in the
  entrypoints slice.
- **Proof:** sameness, `compare.py:381-387` vs `418-424` vs `475-481`
  (identical parameter lists and docstring lines; only the return differs);
  `bench_eval.py:484-485` (the `args` tuple); `runner.py:104,107,288-289`.
- **Public surface:** no (`EvalRunner` and the compare functions are internal;
  no CLI text changes).
- **Risk:** low; the early-stop tests (`test_early_stop.py`) and
  `test_bench_eval_quick.py` cover both halves. Touches `bench_eval.py`, which
  belongs to another slice: coordinate the commit.
- **Proposed commit:** `refactor: one Reference object for --against`
  (code-only).
- **Expected effect on execution time:** none (rows filtered once instead of
  twice; the CSV read dominates).
- **Effort:** M.
- **Depends on:** bench-evals-01.

### bench-evals-03: `runner.py` holds scoring and reuse next to the class; `report.py` imports it for a string

- **Rule or principle:** 7 (long file, mixed purposes), 8 (hub and fan-out),
  3.
- **Where:**
  [runner.py:535-645](../../../src/crisol/application/evals/runner.py#L535-L645)
  (`score`, `mark_truncated`, `recorded_name`, `score_ifeval`, `score_bfcl`,
  `returned_call`),
  [runner.py:662-705](../../../src/crisol/application/evals/runner.py#L662-L705)
  (`item_hash`, `reuse_index`, `ReuseKey` at line 62),
  [report.py:22](../../../src/crisol/application/evals/report.py#L22).
- **What is wrong:** the module docstring says "run items through one model
  and score". It now has three jobs: the `EvalRunner` class (lines 91-532),
  the per-suite scoring dispatch (about 110 lines), and the ADR-0040 reuse
  index (about 45 lines). The file is 705 lines with 17 import lines; three of
  them (`bfcl`, `ifeval_checks`, `gsm8k`) exist only for scoring. `report.py`
  imports `TRUNCATED_PREFIX` from `runner` to count cut answers, so the
  report module pulls in the runner and, through it, every checker. The
  marker is a text prefix that two places match by `startswith`
  (`report.py:139`, `bench_eval.py:665`), so the "truncated" fact lives in a
  string, not a field.
- **Cost of keeping:** the most-changed file of the area (6 commits, 4 since
  v0.9.0) is also the biggest; every eval change re-reads 700 lines. A new
  suite touches `score` (an `if` chain, `runner.py:549-553`) in the middle of
  the runner.
- **Benefit of changing:** `evals/scoring.py` (score, score_ifeval,
  score_bfcl, returned_call, mark_truncated, TRUNCATED_PREFIX) and
  `evals/reuse.py` (ReuseKey, item_hash, reuse_index) leave the runner at
  about 520 lines and 12 imports; `report.py` stops depending on the runner.
- **Churn:** `runner.py` 6 commits; of the 4 since v0.9.0 three touched the
  moved parts or their neighbours.
- **Proof:** sameness of direction, not duplication: `git grep -n "from
  crisol.application.evals.runner import" -- src` gives `report.py:22`,
  `bench_eval.py:36-44`, `tuning/*` users; the moved functions have no use of
  `self` (they are module functions) and are called only from
  `_run_item`/`_reuse_key` (`runner.py:487,490,505,388`). `git grep -n
  "score_ifeval\|score_bfcl\|returned_call\|recorded_name\|mark_truncated" --
  src` outside `runner.py`: no hits.
- **Public surface:** no.
- **Risk:** low; tests import some of these names from `runner`
  (`tests/unit/application/evals/test_runner*.py`); keep the names in the
  runner module for one commit or update the test imports in a tests-only
  commit.
- **Proposed commit:** `refactor: move scoring and reuse helpers out of the
  eval runner` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none (the reuse part benefits from bench-evals-02 and 05
  but does not need them).

### bench-evals-04: The eval run key is a 5-tuple read by position in 3 files

- **Rule or principle:** 7, 2; CLAUDE.md "group related values ... in a typed
  object".
- **Where:**
  [report.py:25-26](../../../src/crisol/application/evals/report.py#L25-L26)
  (`RunKey`, `BaseKey`),
  [report.py:166-185](../../../src/crisol/application/evals/report.py#L166-L185)
  (`run_key`),
  [report.py:366](../../../src/crisol/application/evals/report.py#L366),
  [bench_eval_compare.py:158-165](../../../src/crisol/entrypoints/cli/bench_eval_compare.py#L158-L165).
- **What is wrong:** v0.11.0 grew `RunKey` from 4 to 5 values (`mode`). The
  tuple is unpacked as `model, preset, think, suite, mode = run.key` at
  `report.py:208, 225, 257` and read by index in `find_run`:
  `full_id(run.key[0], run.key[1]) == model_id and run.key[3] == suite`
  (`report.py:366`), and by the CLI as `run.key[2]` and `run.key[4]`
  (`bench_eval_compare.py:158,159,165`). `BaseKey` is the same tuple minus the
  preset, a second positional type to keep aligned (`report.py:26`, built at
  209 and read at 262). Adding the next field (it grew once already) means
  finding every index.
- **Cost of keeping:** a field added in the middle silently shifts `key[3]`;
  mypy does not catch it because the tuple fields are `str` and `bool | None`
  mixed in a way that happens to type-check for `[3]` vs `[4]` (both `str`).
- **Benefit of changing:** a frozen `RunKey` dataclass with named fields;
  `find_run` reads `run.key.model`; the next field is one line.
- **Churn:** `report.py` 2 commits (1 since v0.9.0), entrypoint file in
  another slice.
- **Proof:** sameness, the five unpack/index sites listed above (`git grep -n
  "\.key\[\|= run\.key" -- src`: `report.py:208,225,257,366`,
  `bench_eval_compare.py:158,159,165`, each with the field order assumed).
  Both `[3]` and `[4]` are `str`, so a shift is not a type error.
- **Public surface:** no (the key is not printed).
- **Risk:** low; `test_report.py` and `test_bench_eval_compare.py` cover
  every use. Edits one line range in `bench_eval_compare.py` (another slice).
- **Proposed commit:** `refactor: name the fields of the eval run key`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### bench-evals-05: Model id split and join inline in 7 places while `join_id` exists

- **Rule or principle:** 9 (more than three occurrences), 2.
- **Where:**
  split: [runner.py:386](../../../src/crisol/application/evals/runner.py#L386),
  [runner.py:588](../../../src/crisol/application/evals/runner.py#L588),
  [compare.py:494](../../../src/crisol/application/evals/compare.py#L494),
  [bench/runner.py:235](../../../src/crisol/application/bench/runner.py#L235),
  [bench/report.py:116](../../../src/crisol/application/bench/report.py#L116);
  join: [evals/report.py:334](../../../src/crisol/application/evals/report.py#L334),
  [bench/report.py:286](../../../src/crisol/application/bench/report.py#L286).
- **What is wrong:** `model_id.partition(PRESET_SEPARATOR)` appears five times
  in this slice and `model + (PRESET_SEPARATOR + preset if preset else "")`
  twice (`full_id`). `domain/model_ids.py:100` already has `join_id` and
  `base_of`, used by 6 other modules (`git grep -n "join_id" -- src`), but no
  `split_id`, so each module re-derives it. Two domain constants hold the same
  `":"` (`models.py:10` `PRESET_SEPARATOR`, `model_ids.py:6` `ID_SEPARATOR`),
  which this slice uses from the first. This is the Phase 9 finding
  bench-evals-05 reached again: it was fixed for `join_id` in the app side
  only in part, and the v0.10.0 to v0.11.0 code (runner reuse key,
  `_last_rows`) added two new copies.
- **Cost of keeping:** the reuse key (`runner.py:386`), the reference lookup
  (`compare.py:494`) and the recorded name (`runner.py:588`) must agree on how
  a stored `model`/`preset` pair is split, or reuse and `--against` silently
  stop matching rows; three independent copies of that rule.
- **Benefit of changing:** one `split_id` in `domain/model_ids.py` next to
  `join_id`; the three eval copies and the two bench copies call it.
- **Churn:** `runner.py` 6, `compare.py` 3.
- **Proof:** sameness. `runner.py:386` and `runner.py:588`: both
  `base, _, preset = model_id.partition(PRESET_SEPARATOR)`; `compare.py:494`
  the same line; `bench/report.py:116` the same with `rest`;
  `bench/runner.py:235` keeps only the preset. `git grep -n "PRESET_SEPARATOR"
  -- src` lists them (plus entrypoints, other slices). The test of agreement
  is behavioral: `test_bench_eval_reuse.py` and `test_early_stop.py` use
  `model:preset` ids.
- **Public surface:** no.
- **Risk:** low (private code; an edit in `domain`, so the owner of that slice
  sees it too).
- **Proposed commit:** `refactor: use one split and one join for model ids`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### bench-evals-06: Run modes are string literals in 5 places

- **Rule or principle:** 9, CLAUDE.md "name any literal ... used in a
  comparison".
- **Where:**
  [domain/evals.py:11](../../../src/crisol/domain/evals.py#L11) (`RUN_MODES`),
  [compare.py:24](../../../src/crisol/application/evals/compare.py#L24)
  (`STOPPED_MODE`),
  [compare.py:519](../../../src/crisol/application/evals/compare.py#L519)
  (`mode == "quick"`),
  [runner.py:105](../../../src/crisol/application/evals/runner.py#L105)
  (`mode: str = "full"`),
  [bench_eval.py:358](../../../src/crisol/entrypoints/cli/bench_eval.py#L358),
  [bench_eval_compare.py:179](../../../src/crisol/entrypoints/cli/bench_eval_compare.py#L179).
- **What is wrong:** the three valid modes are one tuple of literals in the
  domain; `quick-stopped` is also a constant in `application` (a second
  spelling of the same value); `"quick"` and `"full"` are bare literals at the
  four other places. A typo (`"quik"`) in the runner or CLI is caught only
  when `EvalResult.__post_init__` runs (`domain/evals.py:221`), at the first
  result, not at the call site. The ADR-0040 mode is also tested in the
  report as `results[0].mode == STOPPED_MODE` (`report.py:141`).
- **Cost of keeping:** adding a mode means editing the tuple, the constant and
  each literal; the compiler finds none of them.
- **Benefit of changing:** `QUICK`, `FULL`, `STOPPED` next to `RUN_MODES` in
  `domain/evals.py` (or a `StrEnum` with `RUN_MODES` derived from it); the 5
  literals become names; `STOPPED_MODE` leaves `compare.py`.
- **Churn:** `domain/evals.py` low; `runner.py` 6.
- **Proof:** sameness. `git grep -n '"quick"\|"full"\|quick-stopped' -- src`
  lists the 6 sites above (the `FULL` hits in `fit_check.py:65` and
  `domain/tuning.py:76` are other enums and are not touched).
- **Public surface:** no (the CSV text of `mode` stays `quick`/`full`/
  `quick-stopped`).
- **Risk:** low.
- **Proposed commit:** `refactor: name the run modes once` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** bench-evals-01 (moves `STOPPED_MODE`).

### bench-evals-07: Application errors speak CLI wording

- **Rule or principle:** 3 (look for what the linter cannot see: application
  code that knows CLI wording).
- **Where:**
  [compare.py:458-472](../../../src/crisol/application/evals/compare.py#L458-L472)
  (`check_reference_build`),
  [compare.py:519-530](../../../src/crisol/application/evals/compare.py#L519-L530)
  (`_checked_score`: `how = "with --quick" if mode == "quick" else "in
  full"`, `"--against needs a reference run of ..."`),
  [runner.py:57-59](../../../src/crisol/application/evals/runner.py#L57-L59)
  (`NO_CALL_HINT`: "does the server run with --jinja?").
- **What is wrong:** messages of the application layer name the CLI flags
  `--against` and `--quick`, and `_checked_score` branches on the mode string
  only to choose the CLI advice. The import-linter cannot see this; if the
  flag is renamed, an application test must change. The same error text is
  also built in two places: `exit_with_error("--against cannot be used with
  `-m auto`")` in `bench_eval.py:480` is the entrypoint's own, consistent
  with the rule; the application messages are the ones that break it.
- **Cost of keeping:** a flag rename (the plan has one such rename already, in
  `--quick`) edits `src/crisol/application` and its tests, not only the CLI.
- **Benefit of changing:** the application raises a plain statement ("the
  reference has no rows for gsm8k with the same items and budget") and the
  entrypoint adds "run it first with --quick". Today the three messages are
  the only application strings in this slice that name a flag.
- **Churn:** `compare.py` 3.
- **Proof:** `git grep -n -e '--against\|--quick\|--jinja' --
  src/crisol/application` shows `compare.py:459,465,520,522` and
  `runner.py:58`; `git grep -n -e '--' -- src/crisol/application/bench
  src/crisol/application/evals | grep -v "^.*#"` shows no other flag in the
  two areas.
- **Public surface:** yes if the wording moves and changes; the text a user
  reads on `--against` errors is pinned by
  `tests/unit/entrypoints/cli/test_bench_eval_quick.py`. Keep it byte-equal
  to make it code-only; if reworded, the owner decides.
- **Risk:** low if byte-equal, medium if not (tests pin the text).
- **Proposed commit:** `refactor: say CLI flags only in the entrypoint`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** bench-evals-01, bench-evals-02 (same functions).

### bench-evals-08: Missing tests for `--against` with several models, with `--presets`, with `-m auto`

- **Rule or principle:** 4 (missing tests get a characterization-test commit),
  6.
- **Where:**
  [bench_eval.py:360-388](../../../src/crisol/entrypoints/cli/bench_eval.py#L360-L388)
  (one runner shared by every entry),
  [bench_eval.py:477-488](../../../src/crisol/entrypoints/cli/bench_eval.py#L477-L488),
  [runner.py:290-301](../../../src/crisol/application/evals/runner.py#L290-L301).
- **What is wrong:** the known low is confirmed. The runner is built once in
  `bench_eval.py:360` and reused for every `model_id` of the loop; `reused`
  is reset in `run` (`runner.py:174`), the `EarlyStop` is built per call
  (`runner.py:292`). Nothing in the tests runs two models with `--against`:
  every `--against` test goes through `run_quick`, which fixes
  `["bench", "eval", "-m", "alpha", "--quick", ...]`
  (`test_bench_eval_quick.py:69-79`); `git grep -n "against" --
  tests/unit/entrypoints` shows 14 uses, all with the single model `alpha`.
  `--presets` plus `--against` (a reference `model` and candidates
  `model:preset`, so the reference and the entries share a base) has no test,
  and the message `--against cannot be used with -m auto`
  (`bench_eval.py:480`) has no test either (`git grep -n "cannot be used
  with" -- tests`: no hits).
- **Cost of keeping:** a change to share state between entries (a cache of the
  rows, a reused `EarlyStop`) would pass the suite and break a two-model run,
  which is the way the user runs a comparison.
- **Benefit of changing:** three characterization tests (two models each get
  their own early stop and their own reuse count; a preset entry against its
  own base; the `auto` refusal), no `src/` change.
- **Churn:** `test_bench_eval_quick.py` 1 commit.
- **Proof:** absence. `git grep -n '"-m"' -- tests/unit/entrypoints/cli/
  test_bench_eval_quick.py test_bench_eval_reuse.py` shows only `alpha`;
  `git grep -n "presets" -- tests/unit/entrypoints/cli/test_bench_eval_quick.py`
  and `test_bench_eval_reuse.py`: no hits; coverage of `runner.py` runs the
  loop once per test.
- **Public surface:** no.
- **Risk:** low (tests only, `src/` byte-identical).
- **Proposed commit:** `test: cover --against with several models, presets and
  auto` (tests-only).
- **Expected effect on execution time:** none (a few fast tests, fakes only).
- **Effort:** S.
- **Depends on:** none (run first, so bench-evals-02 has a net under it).

## Considered and rejected

- **`hashlib.sha256(text.encode("utf-8")).hexdigest()` as a helper** (`runner.py:678`,
  `sample.py:88`, `bench/runner.py:432`). Three occurrences of a one-line
  stdlib call with different slices and inputs; a helper would be longer than
  the call. Rejected (principle 1).
- **`_run_routed` and `_run_items` share a `Counter` plus `ItemProgress`
  build** (`runner.py:233-254`, `290-301`, `323-328`). Two copies, and they
  differ in the stop check, the label, the build lookup and `served_by`. A
  second copy alone does not justify an abstraction (principle 9).
- **`EvalRunner.reused` is public mutable state reset in `run`**
  (`runner.py:150,174`). Reads like a smell but has one reader
  (`bench_eval.py:run_one_entry`) and a test; a return value would change two
  signatures for no gain.
- **Stepdown order in `EvalRunner`**: `_read_build` (called first by
  `_run_items`) is defined last. A real but cosmetic break of CLAUDE.md
  ordering; costs a diff of a method move for no saved read. Fold into
  bench-evals-03 if the class is touched anyway.
- **`early_verdict`, `decision_text`, `sign_test_p` are public but used only
  inside `compare.py` and its tests.** They are tested directly (`test_early_
  stop.py:82-124`); renaming to `_` would only break the tests' imports.
  Rejected, they are small pure functions that read well.
- **Bench package** (`bench/runner.py`, `report.py`, `results_csv.py`):
  unchanged since v0.9.0 (`git diff v0.9.0 HEAD --stat` is empty for it); the
  Phase 9 findings for it were handled; the only new overlap is
  bench-evals-05.
- **`sample.py`, `auto.py`, `suites.py`, the `bfcl.py` object support**: read
  in full, short, ordered as CLAUDE.md asks, docstrings follow the field-list
  style, no duplication found beyond the items above. `QUICK_SIZES` is
  defined next to its single use in `suites.py` as the rule asks.
