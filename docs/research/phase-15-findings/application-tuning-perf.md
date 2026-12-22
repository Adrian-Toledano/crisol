# Application tuning and perf findings (Phase 15)

Slice: `src/crisol/application/tuning/` (40 files, 6,970 lines) and
`src/crisol/application/perf/` (17 files, 3,890 lines). Method:
[../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md). Tests were read only as evidence.

Overall: the area is in good shape. The Phase 9 removals landed
(`git grep -nw free_vram compute_effects clean_leftovers read_samples
unavailable_tools -- src` shows no hits). An AST scan found no function
above 28 body lines and no nesting deeper than 2 (`vram_summary` 28,
`to_row` 24, `report_experiment` 23 are the longest). Every docstring
has `:param`, `:returns:` and `:rtype:`; the only functions without a
docstring are 8 nested closures (see perf-04). No class or constant comes
after a function. `vulture` (isolated environment, hint only) listed 19
unused functions; every one is called from `bootstrap/` or
`entrypoints/` (`git grep -nw`), so none is a finding. Since `v0.9.0`
only 3 commits touched the area (CPU backend, retry and estimates), so
churn ranks little.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| tuning-01 | `flag_values` ignores the `--flag=value` spelling the other flag readers accept | 9, 1 | no | medium | M | fix: read the `=` flag spelling in tuning |
| perf-01 | `cell` is defined three times and `number_or_none` twice, one per CSV module | 9 | no | low | S | refactor: share the CSV cell helpers |
| tuning-02 | `kv_bytes_per_token` is never called in `src`; `extra_context` repeats its body | 6, 9 | no | low | S | refactor: use kv_bytes_per_token in extra_context |
| tuning-03 | `run_one.py` is a hub that also hosts the KV and context helpers other modules import | 7, 8 | no | low | M | refactor: move KV helpers out of run_one |
| tuning-04 | `PhaseStats` carries three fields nothing reads | 6 | no | low | S | refactor: drop unread PhaseStats fields (user decides) |
| tuning-05 | `tune_tools` repeats the "load, plan, read, pick block" prefix | 9 | no | low | S | refactor: one helper for the block prefix |
| perf-02 | `parse_row` is the same function in `perf_csv` and `profile_csv` | 9 | no | low | none | none (close with reason) |
| perf-03 | `ModuleImport.cumulative_us` is read only by tests | 6 | no | low | S | none (close with reason) |
| perf-04 | Eight nested closures have no docstring | 1 | no | low | S | docs: add docstrings to nested probe closures |

Order by value over cost: tuning-01, perf-01, tuning-02, tuning-03,
tuning-05, perf-04, tuning-04. Every commit is code-only, except where a
test must go first (tuning-04) or a characterization test comes first
(tuning-01).

### tuning-01: `flag_values` ignores the `--flag=value` spelling the other flag readers accept

- **Rule or principle:** 9 (the same job done four ways), 1 (the rule
  "one parser per flag syntax" is cheap here), plan 7 note on flag
  spellings (Phase 9 tuning-07 left open).
- **Where:**
  [checks.py:192-206](../../../src/crisol/application/tuning/checks.py#L192-L206),
  [run_one.py:447-458](../../../src/crisol/application/tuning/run_one.py#L447-L458),
  [cpu_backend.py:73-87](../../../src/crisol/application/tuning/cpu_backend.py#L73-L87),
  [fit_check.py:276-289](../../../src/crisol/application/fit_check.py#L276-L289),
  [reload_check.py:58](../../../src/crisol/application/tuning/reload_check.py#L58).
- **What is wrong:** four readers parse llama-server flags, each with its
  own rule. `fit_check.flag_value` (regex) and `cpu_backend.flag_name`
  accept `--cache-type-k=q8_0`. `checks.flag_values` splits on the first
  space only (`name, _, value = line.strip().partition(" ")`), so
  `--cache-type-k=q8_0` becomes the key `"--cache-type-k=q8_0"` with an
  empty value. `run_one.cache_types`, the `kv_cache_est_mb` and
  `extra_ctx_tokens` responses and the ubatch and flash checks in
  `checks.py` all read through it. The spellings are also listed in three
  places: `("--cache-type-k", "-ctk")` in `run_one.py:65` and
  `fit_check.py:262`, and the same flags split long/short in
  `cpu_flags.py:14-15`.
- **Cost of keeping:** a flag written with `=` in an experiment file is
  silently read as "not set": the KV estimate assumes f16 and the checks
  miss it. A new flag spelling means editing up to four modules.
- **Benefit of changing:** one reader (`first_of`/`number_of` on a map
  that splits `=` too) and one table of spellings; the `=` form behaves
  the same in `crisol tune` and `crisol fit`.
- **Churn:** `checks.py` 1 commit, `run_one.py` 4 (from
  `git log --name-only`).
- **Proof:** sameness and divergence. Run in an isolated environment:
  `flag_values(RunSetting(('--cache-type-k=q8_0',)))` returned
  `{'--cache-type-k=q8_0': ''}` and `first_of(v, ('--cache-type-k',
  '-ctk'))` returned `None`. The `=` form is accepted elsewhere and tested
  there (`tests/unit/application/test_fit_check.py:216`,
  `tests/unit/application/tuning/test_cpu_backend.py:154`); no tuning test
  uses it (`git grep -n "cache-type-k=" -- tests` shows only those two
  files and `test_cpu_flags.py`).
- **Public surface:** no (an experiment file value is read differently
  only for the `=` form; no key or option changes). The owner may still
  want to read it, because it is a behavior change.
- **Risk:** medium. It changes what a measurement records for `=` flags;
  characterization tests first.
- **Proposed commit:** two commits. Tests-only: `test: characterize the
  = flag spelling in tuning`. Then code-only: `fix: read the = flag
  spelling in tuning`, with the spellings table shared (Phase 9
  tuning-07).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### perf-01: `cell` is defined three times and `number_or_none` twice

- **Rule or principle:** 9 (merge at the third occurrence), 5.
- **Where:**
  [perf_csv.py:182-190](../../../src/crisol/application/perf/perf_csv.py#L182-L190),
  [store.py:175-183](../../../src/crisol/application/tuning/store.py#L175-L183),
  [bench/results_csv.py:154-162](../../../src/crisol/application/bench/results_csv.py#L154-L162),
  [perf_csv.py:297-306](../../../src/crisol/application/perf/perf_csv.py#L297-L306),
  [bench/results_csv.py:231-240](../../../src/crisol/application/bench/results_csv.py#L231-L240).
- **What is wrong:** `def cell(value): return "" if value is None else
  str(value)` is the same text, docstring included, in three modules.
  `number_or_none` (`float(text) if text else None`) is the same in
  two; `perf_csv.int_or_none` is its sibling. The shared home exists:
  `application/csv_store.py` already holds the append step for these
  files.
- **Cost of keeping:** a change to the "unknown is an empty cell" rule
  (for example the evals CSV, which has its own `flag_text`) means editing
  each copy; the three files must always change together.
- **Benefit of changing:** about 30 lines fewer, one tested place for the
  empty-cell rule.
- **Churn:** `perf_csv.py` 3 commits, `store.py` 2, `results_csv.py` 3.
- **Proof:** `git grep -n 'return "" if value is None else str(value)' --
  src` lists `bench/results_csv.py:162`, `perf/perf_csv.py:190`,
  `tuning/store.py:183` (the line at `store.py:194` differs: it lowercases
  a bool). `git grep -n 'return float(text) if text else None' -- src`
  lists `results_csv.py:240` and `perf_csv.py:306`. Docstrings are
  identical. `profile_csv.py` imports them from `perf_csv`
  (`profile_csv.py:21-24`), so a shared module has four users.
- **Public surface:** no (CSV text is identical).
- **Risk:** low, contract-style tests on all three CSV files exist.
- **Proposed commit:** `refactor: share the CSV cell helpers` (code-only;
  the three modules import from `csv_store.py`).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none. Touches `bench/` and `csv_store.py`, outside this
  slice; the coordinator should schedule it with the bench slice.

### tuning-02: `kv_bytes_per_token` is never called in `src`; `extra_context` repeats its body

- **Rule or principle:** 6 (code no use path reaches), 9.
- **Where:**
  [kv_estimate.py:47-58](../../../src/crisol/application/tuning/kv_estimate.py#L47-L58),
  [run_one.py:480-505](../../../src/crisol/application/tuning/run_one.py#L480-L505).
- **What is wrong:** `kv_bytes_per_token(header, k, v)` is exactly
  `kv_bytes(header, k, v, 1)`. `extra_context` calls `kv_bytes(deps.header,
  k_type, v_type, 1)` itself (line 496) instead.
- **Cost of keeping:** a function that only tests call, plus the same
  expression in the one place that needs it.
- **Benefit of changing:** the name explains the line; or, if the owner
  prefers, delete the function and its 3 tests.
- **Churn:** `kv_estimate.py` 3 commits.
- **Proof:** `git grep -n kv_bytes_per_token -- src docs config` shows
  only the definition (vulture also lists it); tests use it at
  `test_kv_estimate.py:34,46,79`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: use kv_bytes_per_token in extra_context`
  (code-only; the existing tests pass untouched).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** tuning-03 if both are done (the same lines move).

### tuning-03: `run_one.py` is a hub and also hosts helpers other modules import

- **Rule or principle:** 7 (size, first screen), 8 (fan-in and fan-out).
- **Where:**
  [run_one.py](../../../src/crisol/application/tuning/run_one.py)
  (528 lines, 19 imports, imported by 6 modules),
  [noise_run.py:26,204](../../../src/crisol/application/tuning/noise_run.py#L26).
- **What is wrong:** `run_one.py` is the largest module of the slice and
  its module docstring covers retry, reload wait and recording. The last
  third (`cache_types`, `kv_estimate_mb`, `extra_context`, lines 447-505)
  is KV and context arithmetic with no step of the run in it, and
  `noise_run.py` imports `kv_estimate_mb` from it. `kv_estimate.py`
  (58 lines, "KV cache size from the GGUF header") is the natural home;
  it would need `RunDeps`/`RunSetting`, so the helpers should take the
  header and the two types as arguments.
- **Cost of keeping:** the module grows with each response added
  (`run_one.py` has 4 commits, the most in the slice); a reader of the
  run life must skip 60 lines of arithmetic.
- **Benefit of changing:** `run_one.py` falls to about 465 lines and 17
  imports; `noise_run` no longer depends on `run_one` for arithmetic.
- **Churn:** `run_one.py` 4 commits, the highest in the slice.
- **Proof:** `git grep -n "kv_estimate_mb\|extra_context" -- src` lists
  `run_one.py:441,444,461,480` and `noise_run.py:26,204`; fan-in measured
  with `git grep -l "application\.tuning\.run_one" -- src` (6 files).
- **Public surface:** no.
- **Risk:** low, `test_run_one.py` exercises the helpers through
  `run_one`.
- **Proposed commit:** `refactor: move KV helpers out of run_one`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** tuning-02, tuning-01 (the flag reader moves too).

### tuning-04: `PhaseStats` carries three fields nothing reads

- **Rule or principle:** 6.
- **Where:**
  [energy.py:20-40](../../../src/crisol/application/tuning/energy.py#L20-L40).
- **What is wrong:** `max_power_w`, `mean_temp_c` and `max_temp_c` are
  computed (lines 64-66) and never read; only `mean_power_w` feeds
  `energy_per_token`.
- **Cost of keeping:** 3 fields, 3 expressions, 3 `:ivar` lines and
  assertions in `test_energy.py` that pin them.
- **Benefit of changing:** about 12 lines; but the module docstring
  promises "the mean and the maximum of the power and of the temperature"
  as a Phase 7 feature, so the owner decides.
- **Churn:** 1 commit.
- **Proof:** `git grep -nw "max_power_w\|mean_temp_c\|max_temp_c" --
  src tests docs config` shows only `energy.py` and `test_energy.py:51-70`.
  Not a Phase 8 deferral.
- **Public surface:** no (the temperatures in `samples.csv` come from the
  raw sensor samples, not from this class).
- **Risk:** low.
- **Proposed commit:** tests-only first (`test: stop pinning unread phase
  stats`), then `refactor: drop unread PhaseStats fields`. The user
  decides.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tuning-05: `tune_tools` repeats the "load, plan, read, pick block" prefix

- **Rule or principle:** 9 (copies that always change together).
- **Where:**
  [tune_tools.py:132-135](../../../src/crisol/application/tuning/tune_tools.py#L132-L135),
  [tune_tools.py:177-180](../../../src/crisol/application/tuning/tune_tools.py#L177-L180).
- **What is wrong:** `estimate_run_tool` and `run_block_tool` both start
  with `load_experiment_file`, `build_design`, `read_records` and
  `chosen = block if block is not None else next_block(plan, records)`.
  A duplicate-line scan of the slice (5-line windows) found only this
  block and perf-02.
- **Cost of keeping:** low: two copies, 4 lines. A third caller would
  make it three.
- **Benefit of changing:** about 4 lines and one name for the step.
- **Churn:** 2 commits.
- **Proof:** both blocks side by side at the lines above; they differ only
  in what follows (zero-run estimate against `TuneError`).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: one helper for the block prefix`
  (code-only). Rank last: only two copies (principle 9 says wait for the
  third); do it only with another change in the file.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### perf-02: `parse_row` is the same function in `perf_csv` and `profile_csv`

- **Rule or principle:** 9, rejected.
- **Where:**
  [perf_csv.py:225-240](../../../src/crisol/application/perf/perf_csv.py#L225-L240),
  [profile_csv.py:141-156](../../../src/crisol/application/perf/profile_csv.py#L141-L156).
- **What is wrong:** both are `try: return build_row(cells) except
  (KeyError, TypeError, ValueError) as error: raise PerfCsvError(f"{path}:
  row {number}: {error}") from error`; only the row type differs.
- **Cost of keeping:** 10 lines, two copies.
- **Benefit of changing:** one generic helper would need a `Callable` and
  a `TypeVar`, which costs more to read than the 10 lines.
- **Churn:** 1 and 2 commits.
- **Proof:** both bodies at the lines above, identical but for the type.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** none (close with this reason; revisit at a third
  copy).
- **Expected effect on execution time:** none.
- **Effort:** none.
- **Depends on:** none.

### perf-03: `ModuleImport.cumulative_us` is read only by tests

- **Rule or principle:** 6, rejected.
- **Where:**
  [stats.py:17-29](../../../src/crisol/application/perf/stats.py#L17-L29).
- **What is wrong:** the field is parsed from `-X importtime` and never
  read in `src` (`perf_probes.py:163` uses `self_us` only).
- **Cost of keeping:** one field.
- **Benefit of changing:** negligible; the record mirrors the tool's
  output and keeping both columns keeps the parser honest.
- **Churn:** 2 commits.
- **Proof:** `git grep -n "cumulative_us\|\.cumulative" -- src` shows the
  definition and the parser only; tests compare whole `ModuleImport`
  values (`test_stats.py:131,204`).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** none (close with reason).
- **Expected effect on execution time:** none.
- **Effort:** none.
- **Depends on:** none.

### perf-04: Eight nested closures have no docstring

- **Rule or principle:** 1, CLAUDE.md "Every function, method and test has
  `:param` ... `:returns:` plus `:rtype:`".
- **Where:**
  [stack_probes.py:154,179,209,212](../../../src/crisol/application/perf/stack_probes.py#L154),
  [perf_probes.py:211,261](../../../src/crisol/application/perf/perf_probes.py#L211),
  [cli_probes.py:462](../../../src/crisol/application/perf/cli_probes.py#L462),
  [tune_tools.py:107](../../../src/crisol/application/tuning/tune_tools.py#L107).
- **What is wrong:** the nested `cycle`, `call`, `child`, `action` and
  `leftover` have no docstring (AST scan over both folders: these 8 are
  the only functions with none; `cycle` appears four times).
- **Cost of keeping:** the one rule break of the slice; each closure is
  3 to 8 lines, so the cost is small.
- **Benefit of changing:** the rule holds without an exception; the
  alternative is to write down that one-line closures are exempt.
  Recommendation: write the exemption in CLAUDE.md (the owner's file, so
  a proposal) rather than add eight docstrings that restate the line.
- **Churn:** each file 2-3 commits.
- **Proof:** the AST scan listed above (functions without
  `ast.get_docstring`).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: add docstrings to nested probe closures`
  (code-only), or none if the owner accepts the exemption.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Not findings (checked, clean)

- Unused code: vulture's 19 hints in the slice all have a caller in
  `bootstrap/` or `entrypoints/` (for example `run_probe` at
  `entrypoints/cli/perf_tools.py:97`, `load_guard_items` at
  `bootstrap/tune.py:83`, `cpu_tune_blocker` at `bootstrap/tune.py:156`);
  the dataclass-field hints in `tools.py`, `checks.py` and `profile.py`
  are read by the CLI (`by_own_time` at `perf_profile.py:225`).
- Same-named functions across areas (`speed_summary`, `best_candidate`,
  `term_value`, `summarize`) do different jobs: `speed_summary` in
  `perf_probes.py:324` runs the bench, the one in `stack_probes.py:256`
  summarizes a result; the two `term_value` take a tuple of indexes and a
  term name.
- `KIB_PER_MIB = 1024` (`resource_probes.py:15`) is a unit step (KiB to
  MiB), not a second `MIB`; `domain/sizes.py:6` holds the only `MIB`.
- Phase 7 open points in `docs/backlog.md` (error without the block term,
  the `|t| >= 2` rule, the guard at 20 items) are analysis limits, not
  structure; out of scope for this review.
- Stale "(Phase 7)" and "(Phase 10)" tags in 17 module docstrings are
  history, not wrong; no finding.

Stop rule applied: the remaining candidates (module sizes under 430
lines, docstring wording) cost more to change than they return.
