# Unit tests core findings

Scope: `tests/unit/application/**`, `tests/unit/domain/**`,
`tests/unit/config/**` (about 41,000 lines, 2,678 test cases from 1,835 test
functions, 107 files). Read only; nothing outside this file was changed. Method:
[../phase-9-method.md](../phase-9-method.md).

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| tcore-01 | `test_settings.py` shadows the root isolation fixture; four `CRISOL_*` variables leak into unit tests | 4, 13 | no | low | S | test: use the root environment fixture in test_settings |
| tcore-02 | `test_bfcl.py` reads a repo file by a cwd-relative path | 4 | no | low | S | test: locate the shipped BFCL items from the test file |
| tcore-03 | Exact helper copies across test files (TickClock, raise_os_error, raise_on_write, message_of, write_models, load) | 9 | no | low | S | test: share the exact helper copies |
| tcore-04 | `free_vram.py` is used only by its test | 6 | no | medium | S | refactor: remove the unused free_vram module and its test |
| tcore-05 | Seven more functions in `src/` have no caller but their tests | 6 | no | medium | M | refactor: remove functions only tests call (per user decision) |
| tcore-06 | Twelve `ModelSpec` and three `Experiment` builders | 9 | no | low | M | test: one ModelSpec builder and one Experiment builder |
| tcore-07 | The same CSV store behaviors are tested four times | 9 | no | medium | L | test: share CSV store behaviors (only after the store code is shared) |
| tcore-08 | `bench/test_runner.py` is 1,339 lines with 15 inline fakes | 7, 9 | no | low | M | test: move the bench runner fakes to a support module |

Reading notes, with no finding:

- **Slow tests: none.** `uv run pytest tests/unit/application tests/unit/domain
  tests/unit/config -m "not slow" --durations=25 -q`, no `CRISOL_*` in the shell:
  2,678 passed in 8.4 s (4.7 s warm). The slowest call is 0.14 s
  (`test_compare.py::test_the_exact_test_never_disagrees_with_the_range`);
  everything else is 0.02 s or less. No `@pytest.mark.slow` in scope.
  Nothing to speed up here.
- **Model-generated content: none.** Every provider in scope is a fake
  (`FakeLLMProvider` or a subclass written in the test); `git grep -ln
  "openai_compat\|httpx\|OpenAICompat"` over the scope hits only
  `perf/test_profile.py` and `domain/test_errors.py`, and both only use the
  words in text. The IFEval, GSM8K and BFCL tests score hand-written answers.
- **Checked and rejected (principle 1, cost above benefit):**
  - Same test name in two files is not the same behavior. Eight names repeat
    (`test_the_loader_receives_the_given_path` x3, `test_no_runs_is_a_tune_error`
    x2, `test_a_failing_block_becomes_a_tune_error_and_cleans_up` x2,
    `test_a_file_that_cannot_be_read_is_a_readable_error` x2, ...). In each pair
    I compared the bodies: they call different functions
    (`report_experiment` vs `choose_experiment`, `write_named_preset` vs
    `apply_setting`, `tune_tools.run_block` vs `confirm_service.run_block`). Not
    removal candidates.
  - `test_ifeval_checks.py` (`CASES` 82 rows, `EDGE_CASES` 12 rows) against
    `test_ifeval_parity.py` (`PARITY_CASES` 64 rows): I loaded the three tables
    and compared them. No row has the same (id, kwargs, answer) in two tables;
    the same (id, answer) with other kwargs occurs 1 time (checks vs edge) and 3
    times (checks vs parity). No duplicate behavior.
  - Identical test bodies: an AST comparison of every function in scope with
    two or more statements after the docstring found no two identical bodies.
    Only the helper pairs in tcore-03 are identical.
  - Same class names with different behavior (`TimedProvider` in
    `bench/test_runner.py:51` and `perf/test_stack_probes.py:76`, `Rig` x3,
    `Disk` x3, `BrokenUnload` x2, `ScriptedHardware` x2 with different
    scripts): not copies, only a naming collision. Not a finding.
- **Unit tests and `CRISOL_*` shell variables (backlog item):** the root
  [tests/conftest.py](../../../tests/conftest.py#L22-L48) already removes every
  `CRISOL_*` variable for every test (autouse). The only hole is tcore-01.
  `git grep -n -i "shell variable"` over `docs/` and `CHANGELOG.md` finds no
  backlog line with those words; I took the item from the review brief.

### tcore-01: `test_settings.py` shadows the root isolation fixture

- **Rule or principle:** 4 (tests only), 13 (robustness); the review brief's
  backlog item "unit tests must not depend on `CRISOL_*` shell variables".
- **Where:**
  [test_settings.py:24-60](../../../tests/unit/config/test_settings.py#L24-L60),
  [tests/conftest.py:21-48](../../../tests/conftest.py#L21-L48).
- **What is wrong:** `test_settings.py` defines its own autouse
  `isolated_environment`. A fixture with the same name in a module overrides the
  one in `conftest.py`, so for this file the root fixture never runs. The local
  one clears a hand-written list (`ENV_VARIABLES_TO_CLEAR`, 14 names) and
  misses `CRISOL_PERF_DIR`, `CRISOL_TUNE_DIR`, `CRISOL_EVAL_CSV` and
  `CRISOL_MODELS_FILE`, all of which `Settings` reads. It also does not sandbox
  `XDG_DATA_HOME`, `APPDATA` and the colour variables the root one handles.
- **Cost of keeping:** a developer who has exported one of those variables gets
  red tests that say nothing about the cause. Every new `Settings` field needs
  a second edit in the hand list or it leaks again.
- **Benefit of changing:** one isolation rule instead of two; the four leaks
  close; about 25 lines removed from the file (`ENV_VARIABLES_TO_CLEAR` and the
  fixture).
- **Churn:** `test_settings.py` 9 commits (`git log --oneline -- <file>`).
- **Proof:** run from the repo root with the variable exported:
  `CRISOL_PERF_DIR=/zz uv run pytest tests/unit/config/test_settings.py -q`
  gives 1 failed
  (`test_perf_dir_defaults_under_the_home_directory`, `/zz` instead of the
  tmp home); `CRISOL_TUNE_DIR=/zz` gives 1 failed; `CRISOL_EVAL_CSV=/zz` and
  `CRISOL_MODELS_FILE=/zz` give 2 failed each. With eight variables exported
  (`CRISOL_BASE_URL`, `_PROVIDER`, `_RUNTIME`, `_CONFIG`, `_DEFAULT_MODEL`,
  `_MODELS_DIR`, `_THINK`, `_PERF_DIR`) the scope gives 2,677 passed, 1 failed
  (that one test); the first seven are cleared by the local list, so only
  `_PERF_DIR` leaks.
  `HF_TOKEN` is cleared only by the local fixture (`git grep -n HF_TOKEN --
  tests`: only `test_settings.py:38` and `test_bootstrap.py:593`, which sets
  it itself); `HF_TOKEN=x uv run pytest tests/unit -m "not slow"` gives 4,744
  passed, so dropping it from the list is safe, but the commit should keep a
  `monkeypatch.delenv("HF_TOKEN", raising=False)` in the one test that reads
  it (line 570-580).
- **Public surface:** no.
- **Risk:** low; a failing test would show at once. Survivors cannot grow:
  `src/` is untouched.
- **Proposed commit:** `test: use the root environment fixture in
  test_settings`. Tests-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tcore-02: `test_bfcl.py` reads a shipped file by a cwd-relative path

- **Rule or principle:** 4 (robustness of the tests); 9 (the four sibling files
  already locate the repo from `__file__`).
- **Where:**
  [test_bfcl.py:22](../../../tests/unit/application/evals/test_bfcl.py#L22)
  (`ITEMS_PATH = Path("config/bench/bfcl/items.jsonl")`, used at line 417).
- **What is wrong:** the path is relative to the working directory, while
  `test_gsm8k.py:20`, `test_ifeval.py:12`, `test_ifeval_checks.py:16` and
  `test_guard_items.py:15` build it from `Path(__file__)`.
- **Cost of keeping:** the test passes only when pytest runs from the repo
  root.
- **Benefit of changing:** the unit suite runs from any directory; one fewer
  odd test out.
- **Churn:** 1 commit.
- **Proof:** `cd tests && uv run pytest unit/application/evals/test_bfcl.py -q`:
  1 failed, `FileNotFoundError: 'config/bench/bfcl/items.jsonl'`. From the
  repo root: passes. Two other relative strings in scope
  (`test_perf_profiles.py:32` `PLAN`, `test_perf_probes.py:155`) are compared
  as text only, never opened, so they are fine.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: locate the shipped BFCL items from the test
  file`. Tests-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (tcore-03 below could share the root constant, but this
  does not need it).

### tcore-03: Exact helper copies across test files

- **Rule or principle:** 9 (copies that must always change together), CLAUDE.md
  "Fakes ... not in `tests/`" does not apply (these are test helpers, not
  fakes of a port).
- **Where (each pair is a byte-equivalent body by AST comparison):**
  - `TickClock`:
    [perf_support.py:49-68](../../../tests/unit/application/perf/perf_support.py#L49-L68)
    and
    [test_cli_probes.py:74-97](../../../tests/unit/application/perf/test_cli_probes.py#L74-L97).
    `test_cli_probes.py` already sits next to `perf_support.py`, which the
    other perf tests import.
  - `raise_os_error` and `raise_on_write`:
    [test_named_preset.py:109-129](../../../tests/unit/application/tuning/test_named_preset.py#L109-L129)
    and
    [test_scratch_preset.py:206-226](../../../tests/unit/application/tuning/test_scratch_preset.py#L206-L226).
    Both files already import `preset_fakes.py`.
  - `message_of`:
    [test_tuning_messages.py:185](../../../tests/unit/domain/test_tuning_messages.py#L185)
    and
    [test_tuning_runs_messages.py:118](../../../tests/unit/domain/test_tuning_runs_messages.py#L118).
  - `write_models`:
    [test_model_edit.py:127](../../../tests/unit/application/test_model_edit.py#L127)
    and
    [test_model_remove.py:129](../../../tests/unit/application/test_model_remove.py#L129).
  - the experiment-loader stub `load` (record the path, return a fixed
    experiment): 
    [tune_tools_support.py:67](../../../tests/unit/application/tuning/tune_tools_support.py#L67),
    [test_plan_service.py:48 and :226](../../../tests/unit/application/tuning/test_plan_service.py#L48),
    [test_choose_service.py:419](../../../tests/unit/application/tuning/test_choose_service.py#L419),
    and the same shape inside
    [test_report_service.py:258](../../../tests/unit/application/tuning/test_report_service.py#L258):
    five copies.
- **What is wrong:** the same 4 to 25 lines, with docstrings, written again.
- **Cost of keeping:** a change of the helper (for example the message of
  `raise_on_write`) must be made twice, and the second copy is easy to miss
  because the names do not show it.
- **Benefit of changing:** about 100 lines removed (docstrings included).
- **Churn:** each file 1 to 8 commits; low.
- **Proof:** an AST hash of the function bodies (docstring removed, two or more
  statements) over the whole scope returned five identical pairs: `write_models`, `load`
  (`tune_tools_support.py:67` and `test_plan_service.py:48`; `:226` and
  `test_choose_service.py:419`), `__call__` of `TickClock` and `message_of`.
  `raise_os_error` and `raise_on_write` are one statement, below that
  threshold; I compared them by eye (same body, same docstring). `git grep -n "class TickClock"`: 2 hits. `git grep -n "def
  raise_os_error"`: 2 hits.
- **Public surface:** no.
- **Risk:** low; helpers only, no assertion changes.
- **Proposed commit:** `test: share the exact helper copies`. Tests-only.
  Condition for rule 4: every moved helper keeps its body; a failure points at
  the moved code only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tcore-04: `free_vram.py` is used only by its test

- **Rule or principle:** 6 (code no use path reaches), 5.
- **Where:**
  [src/crisol/application/tuning/free_vram.py:1-58](../../../src/crisol/application/tuning/free_vram.py),
  [tests/unit/application/tuning/test_free_vram.py](../../../tests/unit/application/tuning/test_free_vram.py)
  (116 lines, 7 cases).
- **What is wrong:** `free_vram_mb` and `extra_context_tokens` are defined,
  tested, and called by nothing else. The module was added as "derived outputs"
  (plan section line 1397 and the table at line 1449, commits 134-136) and no
  service, entrypoint or bootstrap imports it.
- **Cost of keeping:** 58 lines of source and 116 of tests to read, mutate and
  keep passing; mutation time on a module no user path reaches.
- **Benefit of changing:** 174 lines fewer, one module fewer in
  `application/tuning/` (30 files), and `kv_estimate.py` loses one of its two
  importers.
- **Churn:** 1 commit (`ab16dda`, the Phase 7 squash).
- **Proof:** `git grep -n "tuning.free_vram\|tuning import.*free_vram" --
  src` : no hits. `git grep -n "free_vram_mb\|extra_context_tokens" -- src
  config deploy Makefile scripts`: only the two definitions. Over `docs/`:
  `plan.md:1397` and `plan.md:1449` list the module; no doc describes it as
  used by a command. `vulture src --min-confidence 60` reports no `free_vram`
  line only because the tests import it; the zero-caller proof is the
  `git grep` above. Not deferred work (Phase 8 is the server and the
  deferred list does not name it). The user decides.
- **Public surface:** no.
- **Risk:** medium: it is dead today, but the plan names it, so someone may be
  planning to wire it.
- **Proposed commit:** `refactor: remove the unused free_vram module and its
  test`. This one commit touches `src/` and `tests/`, which rule 4 forbids by
  default; the clean way is a user-approved exception, since a test of a deleted
  module cannot stay and the code cannot go first.
- **Expected effect on execution time:** none on `perf` probes; a few
  milliseconds less in the unit suite.
- **Effort:** S.
- **Depends on:** the user's decision.

### tcore-05: Seven more functions in `src/` have no caller but their tests

- **Rule or principle:** 6, 5. Same shape as tcore-04, smaller.
- **Where (function: defined at, tests that keep it alive):**
  - `compute_effects`:
    [effects.py:44](../../../src/crisol/application/tuning/effects.py#L44);
    [test_effects.py](../../../tests/unit/application/tuning/test_effects.py)
    (137 lines, 6 cases). `fit.py` imports other names from the same module
    (`TERM_JOIN`, `alias_map`, ...), not this one.
  - `read_samples`:
    [samples.py:117](../../../src/crisol/application/tuning/samples.py#L117);
    [test_samples.py](../../../tests/unit/application/tuning/test_samples.py),
    `test_run_one.py`. `run_one.py` imports only `append_samples` and
    `samples_path`.
  - `clean_leftovers`:
    [scratch_preset.py:64](../../../src/crisol/application/tuning/scratch_preset.py#L64);
    `test_scratch_preset.py` only (`docs/walkthrough/phase-7-tune.md:95`
    names it).
  - `render_comparison`:
    [compare.py:170](../../../src/crisol/application/perf/compare.py#L170);
    `perf/test_compare.py` only (7 cases, lines 172-336). `perf_tools.py`
    imports only `ABOVE`, `BELOW`, `NOT_COMPARABLE` and `Comparison`; how
    `crisol perf compare` prints is for the entrypoints reader to confirm
    before anything is removed.
  - `extract_answer`:
    [gsm8k.py:54](../../../src/crisol/application/evals/gsm8k.py#L54);
    `test_gsm8k.py` (and `docs/walkthrough/phase-6-checkpoint-b-eval.md:47`).
  - `children_peak_kb` (a parameter name in `resource_probes.py:35-51`, plus a
    vulture hit at line 54): `test_resource_probes.py` only. Not a clean
    proof: the name is also a parameter, so I mark it a hint, not a finding.
  - `ChatSession.reset`:
    [chat_session.py:115](../../../src/crisol/application/chat_session.py#L115);
    `test_chat_session.py:459` only. `git grep -nE "\.reset\(|def reset" --
    src`: only the definition.
  - `unavailable_tools`:
    [tools.py:370](../../../src/crisol/application/tuning/tools.py#L370) lives
    in `src/` and is used by eight entrypoint test files and two application
    test files, never by `src/`. It is a test double in `src/`; the fakes live in
    `infrastructure/fakes/` by CLAUDE.md. Move, not remove.
- **What is wrong:** each is code a test calls and no use path reaches.
- **Cost of keeping:** about 600 lines of tests (the five files above) and the
  functions behind them, each mutated at every checkpoint.
- **Benefit of changing:** up to 600 lines fewer (soft metric only); fewer
  mutation targets.
- **Churn:** the files are 1 to 2 commits each.
- **Proof:** `git grep -nw "<name>" -- src`: only the definition for
  `compute_effects`, `read_samples`, `clean_leftovers`, `render_comparison`,
  `extract_answer`, `reset`; `git grep -nw "unavailable_tools" -- src`: only
  the definition. `git grep -nw "<name>" -- config deploy Makefile scripts`:
  no hits. `vulture src --min-confidence 60` listed all of them as unused
  (hint only). Docs hits: `extract_answer` and `clean_leftovers` appear in
  walkthroughs (history, not use); the other names have none.
- **Public surface:** no (none is a command, option or setting).
- **Risk:** medium: five are exported helpers of planned features (`tune
  report`, `perf compare` printing) and may be called through names I could not
  grep (none found); the user decides each one.
- **Proposed commit:** one commit per function, each `refactor: remove
  <name>, only a test calls it`, with the same rule 4 exception as tcore-04;
  for `unavailable_tools`, `refactor: move unavailable_tools to
  infrastructure/fakes` (code plus the import in the tests).
- **Expected effect on execution time:** none.
- **Effort:** M for the set.
- **Depends on:** the user's decision; tcore-04 uses the same rule.

### tcore-06: Twelve `ModelSpec` and three `Experiment` builders

- **Rule or principle:** 9 (merge at the third occurrence).
- **Where:**
  - `ModelSpec` builders (12 definitions): `make_spec` in
    [test_llama_swap_config.py:27](../../../tests/unit/application/test_llama_swap_config.py#L27),
    [test_model_remove.py:68](../../../tests/unit/application/test_model_remove.py#L68),
    [test_model_catalog.py:22](../../../tests/unit/application/test_model_catalog.py#L22),
    [test_model_show.py:25](../../../tests/unit/application/test_model_show.py#L25),
    [test_models.py:31](../../../tests/unit/domain/test_models.py#L31),
    [test_model_pull.py:128](../../../tests/unit/application/test_model_pull.py#L128);
    `make_base` in
    [test_model_edit.py:56](../../../tests/unit/application/test_model_edit.py#L56)
    and
    [preset_fakes.py:52](../../../tests/unit/application/tuning/preset_fakes.py#L52);
    `spec` x2 (the file names are in `git grep -n "^def spec"`).
    `ModelSpec(` is written 44 times in 19 files of the scope (73 in 30 files
    of `tests/unit`). `values.update(changes)` plus `# type: ignore[arg-type]`
    appears in 3 of them; `ModelRole.CHAT})` appears 21 times.
  - `Experiment` builders:
    [store_support.py:49](../../../tests/unit/application/tuning/store_support.py#L49),
    [test_design_helpers.py:59](../../../tests/unit/application/tuning/test_design_helpers.py#L59),
    [test_tuning.py:54](../../../tests/unit/domain/test_tuning.py#L54).
    All three build the same valid base with `name="ctx-kv..."`, `seed=7`,
    `Measurement(case="long")`, `Guard("ifeval")`, `file_hash="a" * 64`, then
    `replace(base, **changes)  # type: ignore[arg-type]`. They differ in the
    default factors (`CTX, KV` vs `CTX, BATCH, KV`), responses and design.
    `make_experiment` is called about 150 times in 20 files of the scope.
  - `RunRecord` builders: `make_record` x3
    ([store_support.py:85](../../../tests/unit/application/tuning/store_support.py#L85),
    [analysis_support.py:40](../../../tests/unit/application/tuning/analysis_support.py#L40),
    [test_tuning_runs.py:59](../../../tests/unit/domain/test_tuning_runs.py#L59))
    with different signatures; same remark.
- **What is wrong:** the defaults of a valid object are written again each time
  the object gains a field.
- **Cost of keeping:** a new required `ModelSpec` or `Experiment` field means
  editing every builder; the defaults drift (16384 and 32768 contexts,
  different presets).
- **Benefit of changing:** one valid base per type with the differences as
  keyword overrides; I estimate 150 to 250 lines removed. The `type: ignore`
  count in scope (40) drops where the shared builder is typed once.
- **Churn:** the builders sit in files with 1 to 8 commits.
- **Proof:** sameness by side-by-side reading of
  `store_support.py:57-84`, `test_design_helpers.py:70-87` and
  `test_tuning.py:62-76`: the keyword arguments differ only in factors,
  responses, design and objective. Counts from `git grep -c` as given.
- **Public surface:** no.
- **Risk:** low if each builder keeps its current defaults through arguments;
  the risk is a test relying on a default that the shared builder changes.
  Move one type per commit.
- **Proposed commit:** `test: one ModelSpec builder for the application
  tests`, then `test: one Experiment builder for the tuning tests`.
  Tests-only. Mutation survivors per module must not grow (run `make mutate`
  on the modules the touched tests cover; I did not run it).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none. tcore-03 first helps (smaller diff).

### tcore-07: The same CSV store behaviors are tested four times

- **Rule or principle:** 9 (duplicate tests count), 5.
- **Where:**
  [bench/test_results_csv.py](../../../tests/unit/application/bench/test_results_csv.py)
  (650 lines, 29 tests),
  [evals/test_results_csv.py](../../../tests/unit/application/evals/test_results_csv.py)
  (442 lines, 18),
  [perf/test_perf_csv.py](../../../tests/unit/application/perf/test_perf_csv.py)
  (530 lines, 19),
  [perf/test_profile_csv.py](../../../tests/unit/application/perf/test_profile_csv.py)
  (307 lines, 17 tests).
- **What is wrong:** each file re-states the same behaviors of an append-only
  CSV store: a new file gets the header and rows; a second append keeps one
  header; a missing file reads as empty; an empty file is a new file; an unknown
  header is refused and the file kept; an older header is upgraded and rows
  padded; a bad row names the file or line; a round trip keeps every field. Test
  names show it (for example `test_a_second_write_appends_without_a_second_header`,
  `test_a_second_append_keeps_earlier_rows_and_one_header`,
  `test_append_twice_keeps_one_header_and_all_rows`,
  `test_second_append_keeps_one_header`).
- **Cost of keeping:** a change to the shared rule (for example how an unknown
  header is reported) means four test edits; about 8 behaviors x 4 stores = 32
  tests that say the same thing.
- **Benefit of changing:** a parametrized behavior test over the four stores
  could remove roughly 20 to 24 tests and 300 to 400 lines. This is only worth
  it if the store code is shared first (a src finding for the `application`
  reader); without that, four adapters of different signatures make the
  parametrization heavier than the copies.
- **Churn:** the bench file 1 commit; the others 1 each.
- **Proof:** sameness by test name above and by reading
  `evals/test_results_csv.py:140-285` against
  `perf/test_perf_csv.py` (same arrange and assert, other function names). I
  have not compared every pair; each removed test must name the test that keeps
  the behavior with the same strength, which is why the effort is L.
- **Public surface:** no (CSV headers are untouched; only tests change).
- **Risk:** medium: the four files also hold store-specific tests (migrations
  by column count in bench, `select_run` in profile) that must stay.
- **Proposed commit:** `test: share the CSV store behaviors` (tests-only,
  after a src commit that shares the store code, if the user approves one).
- **Expected effect on execution time:** none measurable (the four files
  run in under 0.1 s together).
- **Effort:** L.
- **Depends on:** a src finding on CSV stores from another reader.

### tcore-08: `bench/test_runner.py` holds 15 fakes between its 55 tests

- **Rule or principle:** 7 (readability), 9; the repo already uses
  `*_support.py` modules for this (`tuning/runner_support.py`,
  `perf/perf_support.py`, `tuning/preset_fakes.py`).
- **Where:**
  [bench/test_runner.py](../../../tests/unit/application/bench/test_runner.py)
  (1,339 lines): classes `TimedProvider` (51), `LoadAwareHardware` (119),
  `CountingHardware` (146), `BrokenUnload` (390), `ScriptedProvider` (619),
  `BrokenRunning` (876), `StepClock` (918), `SlowProvider` (954),
  `InterruptingProvider` (1131), `CountingClock` (1164),
  `TwoTextProvider` (1191), `BuildScriptProvider` (1246),
  `SilentProvider` (1312); helpers `make_runner` (176) and `timings` (650).
  Other large files in scope (`ifeval_checks` 842, `run_one` 818,
  `stack_probes` 812) I read only for duplicates, not for split value.
- **What is wrong:** eight provider subclasses of `TimedProvider` and four
  clocks or hardware fakes are defined in the middle of the test list, so a
  reader scrolls 1,300 lines to find the fixtures; the runner tests of
  `evals/test_runner.py` repeat the same ideas (`make_runner`,
  `BrokenUnload`, a `LoggedRuntime`) with different classes.
- **Cost of keeping:** reading cost on the largest test file; a new runner
  feature adds fakes to a file already 1,339 lines long.
- **Benefit of changing:** the test file drops to about 800 lines; the fakes
  are findable and importable by the evals runner tests, which opens the way
  to merging `BrokenUnload` (two copies with different errors: `ProviderError`
  vs `ProviderUnavailable`, so a shared fake would take the error as an
  argument).
- **Churn:** 6 commits (for comparison `test_settings.py` has 9 and
  `test_model_remove.py` 8).
- **Proof:** `grep -n "^class \|^def [a-z_]*(" test_runner.py | grep -v "def
  test_"` lists 15 non-test blocks; `git grep -c "def test_"` in the file: 55.
  The evals runner file has 4 of its own fake classes (lines 72, 441, 531,
  563).
- **Public surface:** no.
- **Risk:** low (move only).
- **Proposed commit:** `test: move the bench runner fakes to a support
  module`. Tests-only; each test body is unchanged.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.
