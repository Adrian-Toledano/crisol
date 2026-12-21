# Application tuning findings

Area: `src/crisol/application/tuning/**` (7,247 lines, 40 files),
`src/crisol/domain/tuning.py` (626), `src/crisol/domain/tuning_runs.py` (585)
and `src/crisol/config/experiment_file.py` (584). Method:
[../phase-9-method.md](../phase-9-method.md). Read in full: the 40 tuning
modules were read or skimmed for structure, and every module named in a
finding was read in full.

Overall: the area is young and clean. No function is longer than 24 body
lines, the longest file is 472 lines, every file opens with an explanatory
docstring and every file has 1 or 2 commits (Phase 7 only), so churn does
not rank anything yet. The value is in dead code and in four repeated
blocks. The import-linter layers hold: `domain/tuning*.py` is stdlib only
and nothing in the area imports infrastructure.

Proof of absence for the "unused" findings was done with
`uv run --isolated --frozen --with vulture vulture <area> --min-confidence 60`
(hint only), then `git grep -nw <name>` over `src`, `tests`, `docs` and
`config` (the deciding evidence), quoted per finding. `bootstrap.py` and
`entrypoints/` were included in the `src` search.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| tuning-01 | `free_vram.py` is dead; `run_one.extra_context` repeats it | 6, 9 | no | low | S | refactor: remove unused free_vram module |
| tuning-02 | `effects.compute_effects`, `Effect` and a same-named `corner_rows` are dead | 6, 9 | no | low | S | refactor: remove unused effect computation |
| tuning-03 | The "append CSV rows, header when new" block exists four times | 9 | no | low | S | refactor: share the CSV append helper |
| tuning-04 | The KV cache bytes table and formula exist twice | 9 | no | low | M | refactor: one KV cache size module in domain |
| tuning-05 | `clean_leftovers` is dead and a walkthrough says it runs | 6 | no | low | S | refactor: remove unused clean_leftovers |
| tuning-06 | `read_samples` and `samples.parse_row` are never called | 6 | no | low | S | refactor: remove unused sample reader (user decides) |
| tuning-07 | llama.cpp flag spellings and flag parsers repeated across areas | 9 | no | medium | M | refactor: one place for llama-server flag names |
| tuning-08 | `MIB = 1024**2` defined five times | 9 | no | low | S | refactor: one MIB constant in domain |
| tuning-09 | `unavailable_tools` and `refuse` ship in `src/` for tests only | 6 | no | low | S | refactor: move unavailable_tools to fakes |
| tuning-10 | `experiment_file.read_*` read defaults by string through `Any` | 7 | no | low | S | refactor: type the experiment file defaults |
| tuning-11 | Application messages quote CLI commands (recommend: reject) | 3 | no | low | S | none (close with reason) |

Order to do them, by value over cost: 01, 02, 03, 08, 04, 05, 09, 06, 07, 10.
Removals (01, 02, 05, 06, 09) carry a tests-only commit first, because the
tests that call the dead function must go before it can go; see the
"Test commits" note at the end.

---

### tuning-01: `free_vram.py` is dead; `run_one.extra_context` repeats it

- **Rule or principle:** 6 (code no use path reaches), 9 (the same
  formula twice).
- **Where:**
  [free_vram.py:22-58](../../../src/crisol/application/tuning/free_vram.py#L22-L58),
  [run_one.py:424-449](../../../src/crisol/application/tuning/run_one.py#L424-L449),
  [kv_estimate.py:51-64](../../../src/crisol/application/tuning/kv_estimate.py#L51-L64).
- **What is wrong:** `free_vram.py` defines `free_vram_mb` and
  `extra_context_tokens`. Nothing in `src/` calls either. The real path
  is `run_one.extra_context`, which does the same math by hand:
  `usable = max(free - RESERVE_MB, 0.0) * MIB` then
  `usable // kv_bytes(header, k_type, v_type, 1)`, against the module's
  `usable = max(free_mb - reserve_mb, 0) * MIB` then
  `usable // kv_bytes_per_token(header, k_type, v_type)`. Only the
  float-versus-int type of `free` differs. `kv_bytes_per_token` is a
  one-line wrapper called only by this dead module. The plan (line 1449)
  lists `free_vram.py` as a Phase 7 "derived outputs" file, so it was
  written and never wired.
- **Cost of keeping:** 58 lines plus its test file `test_free_vram.py` that
  passes while the used copy in `run_one.py` is the one that matters; a
  change to the headroom rule has two places to edit and a reader cannot
  tell which one runs.
- **Benefit of changing:** about 58 source lines, one module, one
  duplicated `MIB`, and the test file `test_free_vram.py`. The one real
  copy stays in `run_one.py` where it is tested through `run_one`.
- **Churn:** 1 commit (Phase 7, #33).
- **Proof:** `git grep -nw free_vram_mb -- src` no hit outside its
  definition; `git grep -nw extra_context_tokens -- src` no hit outside
  its definition; `git grep -nw kv_bytes_per_token -- src` one hit, in
  `free_vram.py:15,58`. Tests: only `tests/unit/application/tuning/test_free_vram.py`.
  Docs: only `docs/plan.md:1397,1449` (file lists). vulture flagged both
  functions at 60 percent. No string use (not a setting, flag or column).
- **Public surface:** no.
- **Risk:** low; private code, only its own tests reach it.
- **Proposed commit:** `refactor: remove unused free_vram module`.
  Tests-only commit first removing `test_free_vram.py` (state that
  `run_one` tests keep the `extra_ctx_tokens` behavior; check one does,
  else add a characterization test first), then a code-only commit.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-02: `effects.compute_effects`, `Effect` and a same-named `corner_rows` are dead

- **Rule or principle:** 6, 9, 7 (two functions called `corner_rows`).
- **Where:**
  [effects.py:28-70](../../../src/crisol/application/tuning/effects.py#L28-L70)
  (`Effect`, `compute_effects`),
  [effects.py:72-89](../../../src/crisol/application/tuning/effects.py#L72-L89)
  (`corner_rows`),
  [effects.py:156-173](../../../src/crisol/application/tuning/effects.py#L156-L173)
  (`one_effect`),
  [fractions.py:82-92](../../../src/crisol/application/tuning/fractions.py#L82-L92)
  (the other `corner_rows`).
- **What is wrong:** the module docstring promises effects, but the live
  analysis is `fit.fit_model`/`LinearFit` (least squares). `fit.py` imports
  only `TERM_JOIN`, `alias_map`, `distinct_terms`, `term_name` and
  `term_value` from `effects.py`. `compute_effects` (the old
  mean-at-plus-minus-mean-at-minus calculation), the `Effect` class,
  `one_effect` and `effects.corner_rows` have no caller in `src/`. The
  second `corner_rows` has a different meaning than
  `fractions.corner_rows` (records filter versus Yates rows), and
  `design.py` imports the `fractions` one; a reader searching the name
  finds two.
- **Cost of keeping:** about 75 lines of live-looking statistics that no
  report uses, and a misleading file name: the first screen of
  `effects.py` says it computes effects.
- **Benefit of changing:** about 75 lines removed; `effects.py` shrinks to
  the term helpers (about 125 lines) and could take a name that says so
  (rename is a separate finding if the user wants it, not proposed here).
  One fewer `corner_rows`.
- **Churn:** 1 commit (#33).
- **Proof:** `git grep -nw "compute_effects\|one_effect" -- src` shows the
  definition and the one internal call only; `git grep -nw Effect -- src`
  shows `effects.py` only; `git grep -n "effects.corner_rows"` no hit,
  and `design.py:16` imports `corner_rows` from `fractions` (line 10-16).
  Tests: `tests/unit/application/tuning/test_effects.py` (7 hits).
  Docs: no hit. vulture flagged `compute_effects`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: remove unused effect computation`;
  tests-only commit first for the tests of the dead functions, keeping the
  tests of `distinct_terms`, `term_value`, `term_name` and `alias_map`
  (those stay covered through `fit` too).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-03: The "append CSV rows, header when new" block exists four times

- **Rule or principle:** 9 (third occurrence; here the fourth).
- **Where:**
  [store.py:94-105](../../../src/crisol/application/tuning/store.py#L94-L105),
  [samples.py:71-85](../../../src/crisol/application/tuning/samples.py#L71-L85),
  [apply_gate.py:218-236](../../../src/crisol/application/tuning/apply_gate.py#L218-L236),
  [bench/results_csv.py:99-110](../../../src/crisol/application/bench/results_csv.py#L99-L110)
  (outside this area; named, not fixed).
- **What is wrong:** each repeats
  `path.parent.mkdir(...)`, `is_new = not path.exists() or path.stat().st_size == 0`,
  a `csv.writer(io.StringIO())`, the header row when new, the rows, then
  `path.open("a", newline="", encoding="utf-8")` and one `write`. The
  "empty or missing" test also appears as the early exit of
  `store.check_schema` (`store.py:127`). The `store.py` and `samples.py`
  copies are line for line the same apart from the row source;
  `apply_gate.py` differs only in having no `check_schema` call.
- **Cost of keeping:** the one-write-per-append guarantee (stated in the
  `store.py` docstring: "a stopped program leaves whole rows") has four
  places to break. A fifth CSV (the plan keeps adding results files) is a
  fifth paste.
- **Benefit of changing:** about 30 lines out and one tested helper
  `append_csv(path, header, rows)`, for example in
  `application/tuning/store.py` first and moved up later if
  `bench/results_csv.py` joins. The guarantee is then tested once.
- **Churn:** `store.py` 1, `samples.py` 1, `apply_gate.py` 1,
  `bench/results_csv.py` 4.
- **Proof:** the four sites side by side: `store.py:97-104`,
  `samples.py:74-85`, `apply_gate.py:220-236`, `results_csv.py:101-110`.
  `git grep -n "st_size == 0" -- src` lists exactly these plus
  `store.py:127`. `perf_csv.py` and `evals/results_csv.py` use a
  different shape (rewrite on a migration) and are not copies.
- **Public surface:** no, as long as the bytes written are identical
  (CSV headers and cell text unchanged; compare a written file before and
  after).
- **Risk:** low; each writer has tests.
- **Proposed commit:** `refactor: share the CSV append helper`, code-only;
  the existing tests must pass untouched.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-04: The KV cache bytes table and formula exist twice

- **Rule or principle:** 9 (the copies must always change together), 8
  (internal coupling direction).
- **Where:**
  [kv_estimate.py:20-30](../../../src/crisol/application/tuning/kv_estimate.py#L20-L30)
  (`CACHE_TYPE_BYTES`, 9 types) and
  [kv_estimate.py:33-48](../../../src/crisol/application/tuning/kv_estimate.py#L33-L48),
  against
  [fit_check.py:39-44](../../../src/crisol/application/fit_check.py#L39-L44)
  (`BYTES_PER_ELEMENT`, 3 types) and
  [fit_check.py:169-185](../../../src/crisol/application/fit_check.py#L169-L185)
  (`compute_kv_bytes`).
- **What is wrong:** the fractions `f16 (2,1)`, `q8_0 (34,32)` and
  `q4_0 (18,32)` are written in both tables, and both do
  `elements * numerator // denominator`. They differ only in what they
  take: `kv_bytes` takes the GGUF header and pads nothing,
  `compute_kv_bytes` takes elements per token and pads the context to 256.
  `fit_check.py` (a top-level application module used by `model_pull`)
  cannot import from `application.tuning` without an inverted dependency
  (general code depending on a feature package), which is why the copy
  exists. The padded-context rule is in `domain/context_size.py`, the GGUF
  header in `domain/gguf.py`, so the pure arithmetic belongs in domain.
  `fit_check.py` also parses the same `--cache-type-k/-v` flags again
  (see tuning-07).
- **Cost of keeping:** adding a cache type (or fixing one fraction) needs
  both tables edited; a mismatch silently makes `tune` and `model pull`
  disagree on KV size. `fit_check.py` has 4 commits, so it moves.
- **Benefit of changing:** one table, one formula, in a domain module
  (stdlib only, in the style of `context_size.py`); about 25 lines out.
  `fit_check` keeps its `CacheType` enum (3 supported types) and asks the
  shared function.
- **Churn:** `fit_check.py` 4, `kv_estimate.py` 2.
- **Proof:** both tables side by side, `kv_estimate.py:21-30` and
  `fit_check.py:40-44`; the formulas at `kv_estimate.py:47-48,69` and
  `fit_check.py:182-185`. `git grep -nw "CACHE_TYPE_BYTES\|BYTES_PER_ELEMENT" -- src`
  lists only these two modules. Both are exact integer math with the same
  rounding (`//`), so merging is behavior-preserving; the existing
  `fit_check` calibration tests and `kv_estimate` tests (spike S5) cover
  both outputs.
- **Public surface:** no (the `model pull` fit message text must not
  change; compare it).
- **Risk:** low to medium: `model pull` and `tune` both depend on it, and
  `fit_check`'s message numbers are calibrated. Tests are thick on both.
- **Proposed commit:** `refactor: one KV cache size module in domain`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** tuning-01 (removes the `kv_bytes_per_token` caller first).

### tuning-05: `clean_leftovers` is dead and a walkthrough says it runs

- **Rule or principle:** 6 and docs truthfulness.
- **Where:**
  [scratch_preset.py:64-79](../../../src/crisol/application/tuning/scratch_preset.py#L64-L79),
  [phase-7-tune.md:92-95](../../walkthrough/phase-7-tune.md#L92-L95).
- **What is wrong:** `clean_leftovers` removes every leftover scratch
  preset. Nothing calls it. `tune plan` only reports a leftover
  (`plan_service.py:75`, `leftover_preset=find_leftover()`); the
  walkthrough says "`tune plan` reports and cleans leftovers". Either the
  walkthrough is wrong or a feature was dropped. `clean_scratch` (the
  single-preset remove) is the one used.
- **Cost of keeping:** 19 lines and 3 tests for a cleanup the user cannot
  trigger; a doc that promises it.
- **Benefit of changing:** 19 lines out and one false doc line fixed
  (the doc fix is its own docs commit).
- **Churn:** 1 commit.
- **Proof:** `git grep -nw clean_leftovers -- src` shows the definition
  only; `-- tests` shows `test_scratch_preset.py:13,97,110,275`;
  `-- docs` shows the walkthrough line only. `find_leftovers` is still
  used by `scratch_preset.py:75,95`. Not a CLI option, setting or CSV
  column. vulture flagged it.
- **Public surface:** no (no command calls it). If the user wants the
  cleanup as a feature, that is a plan change, not this phase.
- **Risk:** low.
- **Proposed commit:** `refactor: remove unused clean_leftovers`; tests-only
  commit first, then code, then a docs commit for the walkthrough line.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none. User decides: remove, or keep as backlog for a
  `tune clean` command.

### tuning-06: `read_samples` and `samples.parse_row` are never called

- **Rule or principle:** 6 (deferred work is marked, not removed).
- **Where:**
  [samples.py:117-176](../../../src/crisol/application/tuning/samples.py#L117-L176).
- **What is wrong:** `samples.csv` is written on every run
  (`run_one.store_run` -> `append_samples`) and never read by production
  code: energy and phase means are computed in memory from the
  `RequestMeasure.samples` of the run. `read_samples` and its helper
  `parse_row` (about 60 lines) exist for a reader the code does not have.
  Their tests use them as the round-trip check of the file format, so
  they also guard the writer.
- **Cost of keeping:** 60 lines that no command reaches, plus 18 tests in `test_samples.py`
  that mostly test them.
- **Benefit of changing:** about 60 source lines and a smaller test file.
  Counter-risk: a future report that rebuilds curves from `samples.csv`
  (the module docstring says that is the purpose) would need them back.
- **Churn:** 1 commit.
- **Proof:** `git grep -nw read_samples -- src` the definition only;
  `-- docs` no hit; `-- tests` 16 hits in `test_samples.py`. vulture
  flagged it. `git grep -n "samples.csv" -- src` shows the writer path
  (`run_one.py`, `samples.py`) and `config/settings.py`; none reads it.
- **Public surface:** no (the CSV header and rows stay).
- **Risk:** low for the code; the decision is the user's because it is
  "deferred" in spirit (a derived-output feature the plan named).
- **Proposed commit:** `refactor: remove unused sample reader`, after the
  user says the reader is not coming; tests-only commit first, keeping a
  writer test that reads the file with `csv` directly.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-07: llama.cpp flag spellings and flag parsers repeated across areas

- **Rule or principle:** 9, 2 (soft software: a new flag touches many
  files).
- **Where:**
  [checks.py:17](../../../src/crisol/application/tuning/checks.py#L17)
  `V_CACHE_FLAGS`,
  [run_one.py:60-61](../../../src/crisol/application/tuning/run_one.py#L60-L61)
  `CACHE_K_FLAGS`/`CACHE_V_FLAGS`,
  [fit_check.py:234-235](../../../src/crisol/application/fit_check.py#L234-L235),
  [reload_check.py:15](../../../src/crisol/application/tuning/reload_check.py#L15)
  `CONTEXT_FLAGS`, and outside the area
  [bench/runner.py:36](../../../src/crisol/application/bench/runner.py#L36)
  and
  [infrastructure/registry/fields.py:25](../../../src/crisol/infrastructure/registry/fields.py#L25).
- **What is wrong:** the V cache spelling `("--cache-type-v", "-ctv")` is
  written three times and the context spelling `("--ctx-size", "-c")`
  three times (all within one repo). There are also three ways to read a
  flag value: `checks.flag_values` (split a `flag value` line, last wins),
  `fit_check.flag_value` (regex on a joined text, handles `=`) and
  `reload_check.flags_present`/`context_matches` (split the command into
  tokens). They agree today because the inputs are narrow.
- **Cost of keeping:** a new spelling (or the `=` form in tune lines) is
  fixed in some copies and not others; the `=` form is already handled
  in one parser and not the others.
- **Benefit of changing:** the constants (S) cut 6 repeated tuples. The
  parser merge is bigger and can wait. Measure: files that name a llama
  flag today is 6 (`design.csv` figure: files per change for "a new cache
  flag").
- **Churn:** `fit_check.py` 4, `run_one.py` 2, `checks.py` 2,
  `reload_check.py` 2.
- **Proof:** `git grep -n '"--cache-type-v"\|"--ctx-size"' -- src`
  returns exactly the six lines above (plus the CLI option text in
  `entrypoints/cli/model.py:111`, which is a different thing and stays).
  The parsers are side by side at `checks.py:192-205`,
  `fit_check.py:253-262` and `reload_check.py:40-43`.
- **Public surface:** no (flag text in presets is unchanged).
- **Risk:** medium: three areas and two parsers with different edge
  behavior; do the constants first and leave the parsers unless a
  characterization test shows they agree.
- **Proposed commit:** `refactor: one place for llama-server flag names`
  (constants only); parsers merge is a separate later finding if the
  user wants it.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** tuning-04 (same `fit_check.py` lines).

### tuning-08: `MIB = 1024**2` defined five times

- **Rule or principle:** 9 (third occurrence), CLAUDE.md "a cheap constant
  used in only one place is a local; shared values are module constants".
- **Where:**
  [free_vram.py:19](../../../src/crisol/application/tuning/free_vram.py#L19),
  [run_one.py:59](../../../src/crisol/application/tuning/run_one.py#L59),
  [fit_check.py:21](../../../src/crisol/application/fit_check.py#L21),
  [model_list.py:15](../../../src/crisol/application/model_list.py#L15)
  (`2**20`),
  [model_pull.py:28](../../../src/crisol/application/model_pull.py#L28).
- **What is wrong:** the same constant five times, one written another way.
- **Cost of keeping:** low per change, but each `import` pair the
  alternative needs is also small; the real cost is the reader checking
  that the five are equal (they are, `2**20 == 1024**2`).
- **Benefit of changing:** 4 lines; one name in `domain` (stdlib only).
  After tuning-01, four copies remain. Honest note: the gain is small;
  do it together with tuning-04 (same files) or not at all.
- **Churn:** low; each file 1 to 4.
- **Proof:** `git grep -n "^MIB\|1024 \*\* 2\|1024\*\*2\|2\*\*20" -- src`
  returns exactly these five lines.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: one MIB constant in domain`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** tuning-01 (drops one copy), best with tuning-04.

### tuning-09: `unavailable_tools` and `refuse` ship in `src/` for tests only

- **Rule or principle:** CLAUDE.md "fakes live in
  `src/crisol/infrastructure/fakes/`", 6.
- **Where:**
  [tools.py:370-414](../../../src/crisol/application/tuning/tools.py#L370-L414).
- **What is wrong:** `unavailable_tools()` builds a `TuneTools` whose 11
  callables raise; `refuse` exists only for it. No production code calls
  it; `test_tools.py`, `test_tools_messages.py` and
  `tests/unit/entrypoints/cli/test_tune.py` use it as a test base. It is
  a fake sitting in `application/`.
- **Cost of keeping:** 45 lines in the hub module `tools.py` (fan-in 24
  modules) that production never runs, and a rule broken.
- **Benefit of changing:** 45 lines move to `infrastructure/fakes/`;
  `tools.py` shrinks from 414 to about 370 lines and is only types.
- **Churn:** 1 commit.
- **Proof:** `git grep -nw unavailable_tools -- src` the definition only;
  `-- tests` 37 hits in 3 files; `-- docs` no hit. `git grep -nw refuse -- src`
  shows `tools.py` only.
- **Public surface:** no.
- **Risk:** low (tests import path changes, which is a tests-only
  change).
- **Proposed commit:** two commits: `test: import unavailable_tools from
  fakes` is blocked by the rule "tests only", so the order is code-only
  `refactor: move unavailable_tools to fakes` leaving a re-export, then a
  tests-only commit changing the 3 imports, then code-only removal of the
  re-export. Three small commits; or one with a user exception.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-10: `experiment_file.read_*` read defaults by string through `Any`

- **Rule or principle:** 7 (readability), robustness.
- **Where:**
  [experiment_file.py:535-584](../../../src/crisol/config/experiment_file.py#L535-L584),
  callers in `build_design`, `build_measurement`, `build_guard`
  ([experiment_file.py:458-533](../../../src/crisol/config/experiment_file.py#L458-L533)).
- **What is wrong:** `read_int(item, key, defaults: Any, field="")` does
  `int(getattr(defaults, field or key))`. The attribute name is the file
  key as a string, with `field` as an escape when they differ. mypy
  `--strict` cannot see a key that has no such attribute; the error
  appears at run time only when the file omits that key.
- **Cost of keeping:** a rename of a `Design` or `Measurement` field fails
  at the first experiment file that omits the key, not at check time.
- **Benefit of changing:** each call passes the default value
  (`defaults.center_points`), so mypy checks the field and `getattr`,
  `Any` and `field` go; three helpers shrink to a one-line "key or
  default" function (about 15 lines out).
- **Churn:** 1 commit.
- **Proof:** `git grep -n "read_int\|read_float\|read_text" -- src` shows
  the definitions and the calls in this file only. Behavior is the same
  because the default values are the same attributes.
- **Public surface:** no (same file format and same errors; compare the
  error text of a bad number).
- **Risk:** low; `config/` tests cover the defaults.
- **Proposed commit:** `refactor: type the experiment file defaults`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-11: Application messages quote CLI commands (recommend: reject)

- **Rule or principle:** 3 (application code that knows CLI wording).
- **Where:**
  [choose_service.py:60](../../../src/crisol/application/tuning/choose_service.py#L60),
  [confirm_store.py:97](../../../src/crisol/application/tuning/confirm_store.py#L97),
  [report_service.py:52](../../../src/crisol/application/tuning/report_service.py#L52),
  [confirm_service.py:223](../../../src/crisol/application/tuning/confirm_service.py#L223),
  [apply_service.py:120](../../../src/crisol/application/tuning/apply_service.py#L120),
  [tune_tools.py:183](../../../src/crisol/application/tuning/tune_tools.py#L183).
- **What is wrong:** six `TuneError` and report messages say "run
  `crisol tune run` first" and the like. The application layer knows the
  command names; if a command is renamed, six strings change.
- **Cost of keeping:** a rename touches six lines. Commands are public
  surface and renaming them is out of scope for Phase 9 anyway.
- **Benefit of changing:** a hint type or constants would add a type and
  indirection for six strings; larger than the cost it removes.
- **Churn:** 1 commit each.
- **Proof:** `git grep -n "crisol tune" -- src/crisol/application` lists
  the six sites; there is no import-linter break (strings, not imports).
- **Public surface:** yes (these strings are what the user reads, and
  `--help` neighbors them).
- **Risk:** low if left alone; medium if changed (text must match tests).
- **Proposed commit:** none. Close as rejected: rule 3 applied, cost
  (new type, six strings reworded) is larger than the benefit.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

---

## Considered and not raised

- **`tools.py` hub (24 importers):** 22 of them import `TuneError` and a
  few result types from it; this is one cohesive "the tune tool port and
  its report types" module, not a grab-bag. Splitting would add files
  for no change in what edits together. After tuning-09 it is about 370
  lines of types.
- **`effects.term_value` (index form) and `predict.term_value` (name
  form):** same name, different inputs and different errors; two
  occurrences, no shared change reason. Not merged (rule 9: a second
  copy alone does not justify an abstraction).
- **`fit.py` hand-written `solve_least_squares` and `invert`:** about 50
  lines that stand in for numpy. Keeping them avoids a dependency
  (CLAUDE.md "no torch/transformers"; plan principle 8). Not raised.
- **`confirm_store.save_confirmation` uses a plain `write_text`, not an
  atomic write:** a crash mid-write leaves a truncated `confirm.json`
  that `load_confirmation` reports as unreadable. Fixing it changes
  behavior and needs the atomic writer injected (the `Rewrite` callable
  already used by `perf_csv.py` and `evals/results_csv.py`, which both
  define their own `Rewrite` alias: a cross-area duplicate for the
  application-evals/perf readers to name). Out of scope for a
  behavior-preserving phase; noted for the backlog.
- **Domain size:** `domain/tuning.py` (626) and `tuning_runs.py` (585)
  are many small frozen dataclasses with long docstrings, each class
  under 100 lines; vulture and `git grep` show every class used outside
  the file except `NoiseClass`, `Source` and `Summary` (used by
  `domain/tuning_catalog.py`, one importer each) and `AliasGroup` (used
  only inside `tuning_runs.py` by `DesignPlan`). All are reachable; no
  removal.

## Test commits (principle 4)

Findings 01, 02, 05, 06 and 09 delete or move code that has its own tests.
The method says a refactor commit passes the existing tests untouched, so
each is two commits: first tests-only (remove the tests of the dead
function, each naming the test that keeps the same behavior, or "none:
the function is unused"; mutation survivors per module must not grow and
line coverage must not fall), then the code-only removal. Findings 03, 04,
07, 08 and 10 are code-only with tests untouched.

## Cross-area duplicates to hand to other readers (named, not fixed)

- CSV append block: `application/bench/results_csv.py:99-110` (tuning-03).
- `Rewrite` type alias defined in `application/perf/perf_csv.py:61` and
  `application/evals/results_csv.py:46`.
- `MIB` in `application/fit_check.py`, `model_list.py`, `model_pull.py`
  (tuning-08).
- `--ctx-size` spellings in `application/bench/runner.py:36` and
  `infrastructure/registry/fields.py:25` (tuning-07).
