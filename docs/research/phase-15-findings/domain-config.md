# Domain and config findings (Phase 15)

Reader scope: `src/crisol/domain/**` (4,128 lines in 22 modules and `__init__`) and `src/crisol/config/**`. Tests are read only as evidence. Method:
[../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md). Focus: what grew since v0.9.0. `git diff --stat
v0.9.0 HEAD -- src/crisol/domain src/crisol/config` touches 8 files, +290/-8
lines: new `domain/routing.py` (150 lines), `Backend`, `compute_known`,
`licence_from_tags`, `AnswerObject`, `RUN_MODES`, `item_hash`/`mode`,
`Settings.backend`, `reject_auto`, `build_baseline`.

Checks run: `make review-hints` (coverage: no missed line in `domain/` or
`config/`; vulture at 60 percent over both packages: every hit is a dataclass
field, a Protocol method, a pydantic hook or a name `git grep` finds used in
`src`, checked one by one for `ttft_seconds`, `padded_context`, `one_line`,
`kv_elements_per_token`, `side_bytes`, `is_canonical`, `base_of`,
`effective_ttl`, `with_preset`, `normalise_base_url`, `require_length`,
`.usable`); an AST scan of every function in both packages for length over 35
lines, nesting of 3 or more, and missing `:param`, `:returns`, `:rtype` or
docstring (no function fails; the longest is 31 lines).

Result of the Phase 9 follow-up: `domain-04` is settled, `Experiment.baseline`
now has a writer ([experiment_file.py:286](../../../src/crisol/config/experiment_file.py#L286))
and `Factor.integer` is read at
[decode.py:88](../../../src/crisol/application/tuning/decode.py#L88). The
Phase 9 finding `config-04` (stale module sentence) is still open and is
re-filed here as dc15-02.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| dc15-01 | Eval run mode is a string spelled in 6 places over 3 layers | 9, 2 | no (CSV values kept) | medium | M | refactor: one RunMode enum for the eval run mode (code-only) |
| dc15-02 | `experiment_file.py` still says it holds functions only | 7 | no | low | S | docs: fix the file-order sentence (code-only) |
| dc15-03 | `baseline` is wired by position and differently from its siblings | 7 | no | low | S | refactor: name the optional top-level keys (code-only) |

Counts: 3 findings; risk low 2, medium 1, high 0. Stop rule (principle 12)
applied: the other candidates (see "Checked and dropped") cost more than they
save.

## Findings

### dc15-01: Eval run mode is a string spelled in 6 places over 3 layers

- **Rule or principle:** 9 (do not repeat code), 2 (soft software). The same
  fix was already made for suite names (`EvalSuite`, `domain/evals.py:15`).
- **Where:**
  [domain/evals.py:11](../../../src/crisol/domain/evals.py#L11) (`RUN_MODES`),
  [compare.py:24](../../../src/crisol/application/evals/compare.py#L24)
  (`STOPPED_MODE`),
  [compare.py:519](../../../src/crisol/application/evals/compare.py#L519),
  [runner.py:105](../../../src/crisol/application/evals/runner.py#L105),
  [bench_eval.py:358](../../../src/crisol/entrypoints/cli/bench_eval.py#L358),
  [bench_eval_compare.py:179](../../../src/crisol/entrypoints/cli/bench_eval_compare.py#L179).
- **What is wrong:** the three modes live as a tuple in the domain
  (`RUN_MODES = ("quick", "full", "quick-stopped")`) and as loose literals
  outside it: `"quick" if options.quick else "full"`, `mode: str = "full"`,
  `mode == "quick"`, `{"quick", "full"}`. The one constant that exists,
  `STOPPED_MODE`, sits in an application module, not next to `RUN_MODES`, and
  duplicates the third tuple value. A typo in a literal is not caught by
  `EvalResult.__post_init__` when the value never reaches it (the `compare.py`
  and `bench_eval_compare.py` comparisons simply never match).
- **Cost of keeping:** adding a mode (for example a "sample" mode) means
  finding 6 places by text search, in 5 files.
- **Benefit of changing:** one `RunMode(StrEnum)` in `domain/evals.py`
  (`QUICK`, `FULL`, `QUICK_STOPPED`), `RUN_MODES` derived from it as
  `EVAL_SUITES` is; 6 literals become 6 names; the validation message keeps
  its text. CSV values are unchanged (a StrEnum writes its value).
- **Churn:** `domain/evals.py` 4 commits, `compare.py` and `runner.py` grew
  in Phase 14 (PR #83).
- **Proof:** `git grep -n '"quick"\|"quick-stopped"\|"full"' -- src` shows
  exactly: domain/evals.py:11, compare.py:24, compare.py:519,
  runner.py:105, bench_eval.py:358, bench_eval_compare.py:179 (the other
  `FULL = "full"` hits, `fit_check.py:65` and `tuning.py:76`, are different
  enums). Sameness: `STOPPED_MODE` ([compare.py:24](../../../src/crisol/application/evals/compare.py#L24))
  equals the third element of `RUN_MODES`
  ([evals.py:11](../../../src/crisol/domain/evals.py#L11)); nothing ties
  them together.
- **Public surface:** no. The stored `mode` column values stay the same
  strings.
- **Risk:** medium: 5 files over 3 layers, the CSV round trip reads `mode` as
  text (`results_csv.py`), so a test must pin that a stored `"quick"` still
  loads.
- **Proposed commit:** `refactor: one RunMode enum for the eval run mode`.
  Code-only; the existing tests (`test_early_stop.py`, `test_report.py`,
  `test_results_csv.py`) pass untouched because the values are equal strings.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### dc15-02: `experiment_file.py` still says it holds functions only

- **Rule or principle:** 7 (first screen of a module explains it);
  CLAUDE.md "Python files are ordered: constants, classes, functions".
  Open since Phase 9 (`config-04`).
- **Where:** [experiment_file.py:1-6](../../../src/crisol/config/experiment_file.py#L1-L6),
  constants at [L38-73](../../../src/crisol/config/experiment_file.py#L38-L73),
  class `Section` at [L77](../../../src/crisol/config/experiment_file.py#L77).
- **What is wrong:** the docstring says "The module is ordered functions
  only; the top function comes first". The file holds 7 key tuples (one more,
  `BASELINE_KEYS`, since v0.9.0), the `Section` class (about 130 lines) and
  then the functions. The sentence is false on the first screen.
- **Cost of keeping:** a reader looks for the top function at the head of the
  file and finds constants and a class; a new key tuple is added without the
  sentence being questioned.
- **Benefit of changing:** one line, "ordered constants, the `Section`
  class, then functions" (the wording used by 65 other modules, see the
  repeated-line hint).
- **Churn:** 3 commits.
- **Proof:** `sed -n 1,80p` of the file shows the sentence, then
  `TOP_KEYS` to `BASELINE_KEYS`, then `class Section`. `git grep -n
  "functions only" -- src` shows only this file making that claim for a
  module with a class.
- **Public surface:** no.
- **Risk:** low (a docstring).
- **Proposed commit:** `docs: fix the file-order sentence in experiment_file`.
  Code-only (one docstring in `src/`, no test changes).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### dc15-03: `baseline` is wired by position and differently from its siblings

- **Rule or principle:** 7 (readability), 9 (two copies of the same check).
- **Where:** [experiment_file.py:47-49](../../../src/crisol/config/experiment_file.py#L47-L49),
  [build_baseline L534-558](../../../src/crisol/config/experiment_file.py#L534-L558),
  [build_responses L301-304](../../../src/crisol/config/experiment_file.py#L301-L304).
- **What is wrong:** three small points in the Phase 11 addition.
  (a) `TOP_REQUIRED = TOP_KEYS[:-1]` means "every key except the last"; it is
  right only while `"baseline"` stays the last element of `TOP_KEYS`, and
  nothing says so. (b) `build_baseline(top)` takes the top section and looks
  `"baseline" in top.items` itself, while every other `build_*` takes its own
  child section. (c) the "list of text" check is written twice,
  `not isinstance(names, list) or not all(isinstance(name, str) ...)` at L301
  and `not isinstance(flags, list) or not all(isinstance(line, str) ...)` at
  L548, with different messages. The conditional at L552-556 is also wrapped
  in redundant parentheses (`(... in item.items)`).
- **Cost of keeping:** adding an optional top key by appending to `TOP_KEYS`
  in the wrong place silently makes it required, or an optional key placed
  earlier silently makes a later one required.
- **Benefit of changing:** `OPTIONAL_TOP_KEYS = ("baseline",)` and
  `TOP_REQUIRED = tuple(k for k in TOP_KEYS if k not in OPTIONAL_TOP_KEYS)`
  removes the positional trap. Merging the two list checks is optional: only
  two copies, so principle 9 does not ask for it yet; do it at a third.
- **Churn:** 3 commits to the file.
- **Proof:** `git grep -n "TOP_REQUIRED\|TOP_KEYS" -- src tests docs` lists
  the definitions and their uses in `Section.allow`/`build_experiment`; no
  other consumer depends on the order. Both list checks shown by line above;
  the two messages differ ("must be a list of names" and "must be a list of
  text").
- **Public surface:** no (the file format and its messages stay).
- **Risk:** low: tests for a missing key and for the baseline exist in the
  experiment-file tests; the change is private.
- **Proposed commit:** `refactor: name the optional top-level keys of the
  experiment file`. Code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Checked and dropped (no finding)

- `routing.py` (150 lines): ordered, every method has the full field list, the
  longest method is 15 lines; `check_alias` raises `ValueError` as the
  dataclass validation of the other modules does. No change.
- The word `auto` is refused in three validators: `check_alias`
  ([routing.py:139](../../../src/crisol/domain/routing.py#L139)),
  `Settings.reject_auto`
  ([settings.py:143](../../../src/crisol/config/settings.py#L143)) and the
  registry loader
  ([yaml_registry.py:286](../../../src/crisol/infrastructure/registry/yaml_registry.py#L286)).
  All three use the one constant `AUTO`; the messages and the exception types
  differ (`ValueError`, pydantic, `ConfigError`), so one helper would need a
  translation layer. It costs more than it saves; kept.
- Unused code: none proven. Every vulture hit has a use in `src` (listed in
  the intro). `licence_from_tags` has two users
  (`http_store.py:177`, `hub_store.py:186`) and `AnswerObject` is used by
  `bfcl.py:166` and `bfcl.py:352`.
- `Backend = Literal["cuda", "cpu"]` is compared as a literal
  (`== "cpu"`) in 5 application and bootstrap places; two values, no third
  mode planned (plan Phase 13), so a literal is cheaper than an enum.
- `domain/ports.py` (505 lines, 20 commits) grew by 25 lines
  (`compute_known`, `licence`); still one file per ADR-0002, and each port
  carries `Since:`. The only nit is the form `Since: v0.5.0` at
  [ports.py:433](../../../src/crisol/domain/ports.py#L433) against `0.4`
  elsewhere; not worth a commit.
