# Other tests and test configuration findings

Scope: `tests/unit/infrastructure`, `tests/unit/entrypoints`,
`tests/unit/scripts`, `tests/unit/deploy`, `tests/unit/architecture`, the
loose files in `tests/unit/`, `tests/contracts/**`, `tests/integration/**`,
`tests/fixtures/**`, `tests/conftest.py`, and the pytest, ruff, mypy and
import-linter sections of `pyproject.toml` and the Makefile targets.
Out of scope: `tests/unit/application`, `tests/unit/domain`,
`tests/unit/config`.

Baseline measured on this branch (fast suite, `uv run pytest`): 4992 passed,
56 deselected, 27.88 s. 1676 test functions in this scope. All findings
below are tests-only commits (principle 4): `src/` stays byte-identical, and
the coordinator runs `make mutate` on the modules each removed test covered
before the commit (survivors per module must not grow). I did not run it.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| tests-other-01 | The group-kill test passes after 60 s without the group kill, and races on the pid file | 4, 7 | no | low | S | test: make the runner group-kill test fail fast and not race |
| tests-other-02 | Safe-write failure modes are tested in three layers (11 same-named pairs) | 9, 5 | no | low | M | test: keep one CLI test per safe-write failure, drop restated ones |
| tests-other-03 | `ANSI_ESCAPE` and `plain` copied 8 times though the fixture already turns colour off | 9 | no | low | S | test: one shared plain-text helper for CLI tests |
| tests-other-04 | CLI test scaffolding copied per file (`make_tools` 9, `install` 8, `Calls` 6, `Project` 3, `leftovers` 3) | 9, 2 | no | low | M | test: share CLI test scaffolding in support modules |
| tests-other-05 | Live tests repeat `docker`, `pinned_image`, `throwaway`, wait loops (4 / 2 / 4 / 4 copies) | 9 | no | low | M | test: share the live docker helpers |
| tests-other-06 | Contract harness plumbing: 8 identical Factory classes, a 7-type union, 7 identical fixtures, and a sensor copy outside conftest | 9, 2 | no | low | S | test: one generic harness factory for the contract tests |
| tests-other-07 | Scaffolding tests "package is importable" (4 cases) and an obsolete docstring | 5, 6 | no | low | S | test: remove the package-importable scaffolding tests |
| tests-other-08 | Two near-identical sensor reading tests | 9 | no | low | S | test: drop the duplicate sensor row test |
| tests-other-09 | Two fresh-interpreter tests prove the same `huggingface_hub` laziness | 9, 5 | no | low | S | test: drop the hub module import subprocess test |
| tests-other-10 | Four copies of the "fake is exported" test | 9 | no | low | S | test: one parametrized fakes export test |
| tests-other-11 | Wall-clock assertion in a contract test | 7 | no | low | S | test: mark the one-second sensor read test slow-only |

Checked and clean (no finding): `CRISOL_*` leaks (see the end), unused
fixture files, contract tests used by one implementation, slow-test cost.

### tests-other-01: The group-kill test passes after 60 s without the group kill, and races on the pid file

- **Rule or principle:** 7 (a test must fail for the right reason, fast);
  CLAUDE.md "write the failing test first and confirm it fails for the right
  reason".
- **Where:** [test_perf_tooling.py:578-600](../../../tests/unit/scripts/test_perf_tooling.py#L578-L600),
  runner at [perf_tooling.py:646-672](../../../scripts/perf_tooling.py#L646-L672).
- **What is wrong:** The test runs `sh -c "sleep 60 & echo $! > pidfile; wait"`
  with a 0.15 s cap, then polls `os.kill(pid, 0)` for 2 s. Two defects.
  (a) If `os.killpg` were replaced by `process.kill()`, only `sh` dies. The
  background `sleep` keeps the stdout pipe open, so `process.communicate()`
  after the kill blocks until the `sleep` ends by itself (60 s). Then
  `kill(pid, 0)` raises `ProcessLookupError` and the test passes. The
  assertion `the grandchild survived` is never reached, so the test gives
  the same green result for the bug and for the fix, only 60 s later. Its
  sibling at line 868 does assert `elapsed < 4`; this one does not.
  (b) `pidfile.read_text()` runs right after the 0.15 s cap. On a loaded CI
  machine `sh` may not have written the file yet (FileNotFoundError, or an
  empty string and `int("")` ValueError). A grandchild that was killed but
  not yet reaped (a zombie under a container with no init) still answers
  `kill(pid, 0)`, so a correct run can fail.
- **Cost of keeping:** a regression in the group kill is reported as a 60 s
  hang or a pass; the flaky read can fail CI on a correct change.
- **Benefit of changing:** the test proves the group kill in under 2 s and
  stops depending on timing luck. Fast-suite time: none.
- **Churn:** 2 commits.
- **Proof:** sameness, both tests side by side: line 578 has no elapsed
  assertion; line 862-872 (`test_the_runner_stops_a_slow_command_with_code_124`)
  asserts `time.monotonic() - started < 4`. The runner reads
  `process.communicate()` after the kill (line 670), which waits for the pipe
  to close. Reasoned from the code, not run against a mutated runner.
- **Public surface:** no.
- **Risk:** low (a script test, scripts are not in the package).
- **Proposed commit:** `test: make the runner group-kill test fail fast and
  not race` (tests-only). Add an elapsed bound, wait for the pid file with a
  short poll before the timeout starts (a 5 s cap on the child, then assert
  the 124 code), and treat only `ProcessLookupError` or a zombie state as
  gone.
- **Expected effect on execution time:** none on the suite (0.20 s today).
- **Effort:** S.
- **Depends on:** none.

### tests-other-02: Safe-write failure modes are tested in three layers

- **Rule or principle:** 9 (duplicate tests count); 5.
- **Where:** [test_safe_write.py:99](../../../tests/unit/infrastructure/files/test_safe_write.py#L99),
  [:217](../../../tests/unit/infrastructure/files/test_safe_write.py#L217),
  [:262](../../../tests/unit/infrastructure/files/test_safe_write.py#L262);
  [test_connect_write.py](../../../tests/unit/entrypoints/cli/test_connect_write.py)
  lines 242, 319, 347, 377, 403, 478, 499, 542;
  [test_connect_copilot_write.py](../../../tests/unit/entrypoints/cli/test_connect_copilot_write.py)
  lines 205, 310, 336, 366, 504, 558, 579, 624.
- **What is wrong:** `comm` over the test names shows 11 tests with the same
  name in `test_connect_write.py` and `test_connect_copilot_write.py`
  (`a_backup_never_overwrites_an_older_one`, `a_failing_replace_leaves_the_original`,
  `a_partial_write_leaves_the_original`, `a_file_changed_meanwhile_is_not_replaced`,
  `a_dangling_symlink_exits_1_and_creates_nothing`,
  `a_non_utf8_file_exits_1_without_a_traceback`,
  `a_failing_validation_leaves_the_original`,
  `a_failure_creating_a_new_file_leaves_nothing`,
  `bad_existing_file_exits_1_and_changes_nothing`,
  `creates_the_file_and_its_parent`, `path_is_honoured_and_home_untouched`).
  Three of them also exist in `test_safe_write.py`. The routine is one
  function (`infrastructure/files/safe_write.py`) that both commands reach
  through `build_safe_writer`, so each failure mode is exercised up to three
  times. The CLI copies add the exit code and the stderr wording; the
  mechanics (original kept, no temp file, no backup) are restated.
- **Cost of keeping:** about 22 tests and 600 lines changed together when
  the safe-write contract moves; `test_connect_copilot_write.py` has 4
  commits, `test_connect_write.py` 3.
- **Benefit of changing:** keep the mechanics in `test_safe_write.py` (one
  place) and one CLI test per failure that checks only exit code and message,
  parametrized over the two commands. Soft metric: about 300 lines out.
- **Churn:** `test_connect_copilot_write.py` 4, `test_connect_write.py` 3,
  `test_safe_write.py` 2.
- **Proof:** sameness. Example, backup collision: CLI copy
  (test_connect_write.py:242-261) checks one collision (`-1`); the safe_write
  copy (test_safe_write.py:99-117) checks two (`-1`, `-2`) and the returned
  name, so it is the stronger. Replace failure: CLI copy (319-345) asserts
  exit 1, stderr text and no leftovers; safe_write copy (217-233) asserts the
  OSError, original bytes and only the file. The removal bar is a named
  test of the same strength: only the backup test is strictly subsumed
  (`test_safe_write.py::test_a_backup_never_overwrites_an_older_one`). The
  others stay as one parametrized CLI test each, because the exit-code
  mapping is not covered below the CLI. Mutation survivors must be checked
  on `connect.py`, `safe_edit.py` and `safe_write.py` before the commit.
- **Public surface:** no.
- **Risk:** low (tests only), medium if more than the backup pair is removed
  without a mutation run.
- **Proposed commit:** `test: keep one CLI test per safe-write failure, drop
  restated ones` (tests-only).
- **Expected effect on execution time:** none measurable (fast suite).
- **Effort:** M.
- **Depends on:** tests-other-04 (shared `prepare`, `write_args`,
  `backups`, `leftovers`).

### tests-other-03: `ANSI_ESCAPE` and `plain` copied 8 times

- **Rule or principle:** 9 (merge at the third copy); 1.
- **Where:** `ANSI_ESCAPE = re.compile(...)` in
  [test_bench.py:46](../../../tests/unit/entrypoints/cli/test_bench.py#L46),
  [test_bench_eval.py:47](../../../tests/unit/entrypoints/cli/test_bench_eval.py#L47),
  [test_bench_eval_compare.py:22](../../../tests/unit/entrypoints/cli/test_bench_eval_compare.py#L22),
  [test_bench_eval_report.py:33](../../../tests/unit/entrypoints/cli/test_bench_eval_report.py#L33),
  [test_bench_report.py:27](../../../tests/unit/entrypoints/cli/test_bench_report.py#L27),
  [test_chat.py:49](../../../tests/unit/entrypoints/cli/test_chat.py#L49),
  [test_doctor.py:47](../../../tests/unit/entrypoints/cli/test_doctor.py#L47),
  [test_main.py:20](../../../tests/unit/entrypoints/cli/test_main.py#L20);
  `def plain` in 7 of them (4 take a `str`, 3 take a `Result`).
- **What is wrong:** the same regex and a 10-line documented function are
  pasted in each file, 91 call sites in total. `tests/conftest.py`
  `disable_terminal_colours` already makes Typer output plain for every test,
  so the helper may be dead weight; that is not proven.
- **Cost of keeping:** 8 regexes and 7 functions (about 70 lines) to keep in
  step.
- **Benefit of changing:** one helper in a support module (about -65 lines),
  or, if the colour switch makes it unnecessary, removal of the calls.
- **Churn:** `test_bench.py` 8 commits (the others 1 to 4).
- **Proof:** `git grep -n "ANSI_ESCAPE =" tests` lists the 8 lines above, all
  with the identical pattern `\x1b\[[0-9;]*m`; `git grep -c "plain(" tests`
  gives 7+13+11+22+18+9+11 per file. Whether any test output holds an escape
  code was not tested (that needs a run with `plain` as identity).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: one shared plain-text helper for CLI tests`
  (tests-only). Step 1 only merges; dropping the calls is a second commit
  after a run with `plain` as identity passes.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-other-04: CLI test scaffolding copied per file

- **Rule or principle:** 9, 2 (a change to a tool bundle touches many test
  files).
- **Where:** `def make_tools` in `test_perf_compare.py:51`,
  `test_perf_group.py:67`, `test_perf_profile.py:56`, `test_perf_report.py:86`,
  `test_perf_run.py:70`, `test_tune_apply.py:88`, `test_tune_confirm.py:76`,
  `test_tune_noise.py:57`, `test_tune_run.py:87` (9);
  `def install` in `test_bench.py:161`, `test_bench_eval.py:140`,
  `test_connect.py:68`, `test_doctor.py:126`, `test_model.py:69`,
  `test_model_pull.py:84`, `test_tune.py:41`, `test_ui.py:35` (8; the
  `bench` and `bench_eval` bodies are identical except the module name);
  `class Calls` in `test_perf_group.py:38`, `test_perf_profile.py:34`,
  `test_perf_report.py:24`, `test_perf_run.py:30`, `test_tune_noise.py:38`,
  `test_tune_run.py:41` (6); `class Project` in `test_model_apply.py:47`,
  `test_model_edit.py:44`, `test_model_remove.py:47` (3, two fields in
  common); `make_summary` (3); `run_report` (3); `leftovers` (3, bodies
  identical but for the file name: `test_connect_copilot_write.py:108`,
  `test_connect_write.py:307`, `test_validate.py` in llamaswap); `prepare`,
  `write_args`, `backups` (2 copies each, connect write files);
  `read_csv` (2, `test_bench.py:66`, `test_bench_eval.py:100`).
- **What is wrong:** each CLI file builds its own fake tool bundle, its own
  recording `Calls` and its own monkeypatch installer. The bodies differ by
  field names, so a full merge is not possible; the identical ones are
  mergeable now.
- **Cost of keeping:** adding a field to a tool bundle (for example a new
  `perf` probe) edits up to 5 test files; new test files copy the pattern.
- **Benefit of changing:** merge at the third copy only: `leftovers` (3),
  `install` for the `build_container` pair (2 identical + bench), `Project`
  base class (3), a `read_csv` shared with `tests/unit/csv_support.py`.
  Leave `make_tools` and `Calls` as they are unless the field sets match.
  Soft metric: about -150 lines. Files per change: one fewer file per
  scaffolding change.
- **Churn:** `test_bench.py` 8, `test_connect_write.py` 3.
- **Proof:** sameness, `git grep -n "^def install\|^def make_tools\|^class
  Calls\|^class Project\|^def leftovers" tests` gives the lines above.
  `leftovers` bodies: `names = [p.name for p in directory.iterdir()]` then
  `sorted(n for n in names if n != FILE and ".bak-" not in n)`; the only
  difference is the literal file name. `test_perf_group.py:38` and
  `test_perf_report.py:24` `Calls` differ in fields (7 vs 2), so they are not
  copies.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: share CLI test scaffolding in support modules`
  (tests-only; one commit per helper family if the coordinator prefers).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### tests-other-05: Live tests repeat the docker helpers

- **Rule or principle:** 9.
- **Where:** `def docker` in
  [test_live_config_reload.py:48](../../../tests/integration/test_live_config_reload.py#L48),
  [test_live_open_webui.py:103](../../../tests/integration/test_live_open_webui.py#L103),
  [test_live_preset_routing.py:102](../../../tests/integration/test_live_preset_routing.py#L102),
  [test_live_validate_exec.py:48](../../../tests/integration/test_live_validate_exec.py#L48);
  `def pinned_image` in `test_live_config_reload.py:65` and
  `test_live_validate_exec.py:65`; `def throwaway` fixture in
  `test_live_bench.py:83`, `test_live_eval.py:83`,
  `test_live_preset_routing.py:330`, `test_live_tune_block.py:157`; wait
  loops `wait_for_reload`, `wait_until_2xx`, `wait_until_up` (3 variants).
  Docker-less fakes also have `tests/unit/entrypoints/cli/docker_support.py`.
- **What is wrong:** `pinned_image` is not even the same in its two copies:
  config_reload parses `.env` with `read_env_file`, validate_exec parses it
  with a manual `partition("=")` loop (lines 75-80). `throwaway` in bench and
  eval differs only in the container prefix constant
  (`BENCH_CONTAINER_PREFIX` vs `EVAL_CONTAINER_PREFIX`). All are `slow`
  tests, so nothing in `make check` runs them and drift goes unseen.
- **Cost of keeping:** a fix to the docker call (the 60 s timeout, the
  image skip rules) has to be made in 4 places; the two `.env` parsers can
  disagree.
- **Benefit of changing:** one `tests/integration/docker_support.py` with
  `docker`, `pinned_image` and a throwaway-fixture factory taking the
  prefix. Soft metric: about -120 lines.
- **Churn:** 1 commit each (new in Phase 5 to 7).
- **Proof:** sameness. `docker`: config_reload and validate_exec bodies are
  identical (`subprocess.run(("docker", *args), capture_output=True,
  text=True, check=False, timeout=60)`); preset_routing adds a `timeout`
  parameter. `throwaway` in bench/eval: lines 83-100 identical except the
  prefix. `git grep -n "^def docker\|^def pinned_image\|^def throwaway"
  tests/integration` lists them. Slow tests cannot be run here (no Docker, no
  GPU), so the merge must be reviewed by reading.
- **Public surface:** no.
- **Risk:** medium: the tests cannot run in the fast suite, so a broken
  merge is seen only on the user's machine.
- **Proposed commit:** `test: share the live docker helpers` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### tests-other-06: Contract harness plumbing is copied per port

- **Rule or principle:** 9, 2 (adding a port touches the conftest in four
  places).
- **Where:** `class ...Factory` in
  [harness.py:64](../../../tests/contracts/harness.py#L64),
  [model_registry_harness.py:48](../../../tests/contracts/model_registry_harness.py#L48),
  [hardware_harness.py:46](../../../tests/contracts/hardware_harness.py#L46),
  [runtime_harness.py:61](../../../tests/contracts/runtime_harness.py#L61),
  [model_config_harness.py:55](../../../tests/contracts/model_config_harness.py#L55),
  [model_store_harness.py:45](../../../tests/contracts/model_store_harness.py#L45),
  [editor_harness.py:80](../../../tests/contracts/editor_harness.py#L80),
  [sensor_harness.py:41](../../../tests/contracts/sensor_harness.py#L41);
  [conftest.py:49-80](../../../tests/contracts/conftest.py#L49-L80) (7-type
  union in `parametrize_factory`) and fixtures at lines 83-210;
  [test_gpu_sensor.py:23-48](../../../tests/contracts/test_gpu_sensor.py#L23-L48).
- **What is wrong:** 8 frozen dataclasses with the same three fields
  (`name`, `build`, `slow`) and the same docstring shape. `conftest.py`
  holds a `parametrize_factory` whose parameter type is a 7-way union and 7
  fixtures that differ only in the factory list and return type. The sensor
  contract is not in conftest: `test_gpu_sensor.py` carries its own copy of
  `parametrize_factory` and its fixture, so there are two
  `parametrize_factory` functions.
- **Cost of keeping:** a new port adds a Factory class, a union member and a
  fixture (3 edits, 9 commits on `conftest.py` already); the sensor copy can
  drift from the conftest one.
- **Benefit of changing:** one `HarnessFactory[Harness]` generic dataclass
  (mypy `--strict` handles it) and one fixture helper. Soft metric: about
  -90 lines, one fewer place per new port.
- **Churn:** `tests/contracts/conftest.py` 9 commits.
- **Proof:** sameness. The 8 `class XFactory` blocks hold the same 3 fields
  (checked by reading all 8); `parametrize_factory` exists at
  `conftest.py:49` and `test_gpu_sensor.py:23`.
- **Public surface:** no.
- **Risk:** low (contract tests would fail loudly on a bad merge).
- **Proposed commit:** `test: one generic harness factory for the contract
  tests` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-other-07: Scaffolding "package is importable" tests

- **Rule or principle:** 5, 6 (a test no behavior needs), 1.
- **Where:** [test_tuning_packages.py:1-33](../../../tests/unit/test_tuning_packages.py#L1-L33)
  (3 parametrized cases), [test_perf_packages.py:15-27](../../../tests/unit/test_perf_packages.py#L15-L27)
  (first test).
- **What is wrong:** the files were made so parallel pieces would not edit
  the same `__init__.py` (docstring: "Tests for the empty packages the Phase
  7 pieces build in"). That job is over. Each test only asserts `hasattr(
  module, "__path__")` after an import. Any real import of the same package
  already fails if it is missing.
- **Cost of keeping:** 4 tests, 60 lines, a docstring that is wrong today.
- **Benefit of changing:** -60 lines; no behavior lost.
- **Churn:** 1 commit each.
- **Proof:** removal bar, named tests with the same or higher strength:
  `crisol.infrastructure.sensors` is imported by
  `tests/unit/infrastructure/test_nvidia_smi_sensor.py` (and
  `tests/contracts/sensor_harness.py`); `crisol.application.perf` by
  `tests/unit/application/perf/perf_support.py:16-17`;
  `crisol.application.tuning` by `tests/unit/test_bootstrap_tune.py`;
  `tests.unit.application.tuning` is collected by pytest itself. `git grep
  -n "tuning_packages\|perf_packages"` finds no other reference (docs
  excluded). The second test of `test_perf_packages.py` (the command group
  has four commands and the root help names it) is a real test and stays.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: remove the package-importable scaffolding
  tests` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-other-08: Two near-identical sensor reading tests

- **Rule or principle:** 9.
- **Where:** [test_nvidia_smi_sensor.py:149-160](../../../tests/unit/infrastructure/test_nvidia_smi_sensor.py#L149-L160)
  (`test_a_row_is_parsed_into_a_reading`) and
  [:415-426](../../../tests/unit/infrastructure/test_nvidia_smi_sensor.py#L415-L426)
  (`test_each_column_goes_to_its_own_reading_field`).
- **What is wrong:** both feed a nine-field row and assert `sensor.read()`
  equals one `GpuReading` built from the nine distinct values; the first
  uses the shared `SMI_ROW` (`92.5, 61.0, 2100, ...`), the second an inline
  row. Both would catch a swapped column.
- **Cost of keeping:** 12 lines; the next column added is edited twice.
- **Benefit of changing:** one fewer test to keep in step.
- **Churn:** 1 commit.
- **Proof:** sameness, both expectations list 9 distinct values and use the
  same `sensor_for` helper; the only difference is `0x8` (hw_slowdown) in
  the second against `sw_power_cap` in the first, which the throttle-mask
  tests at lines 272-310 and 459 already specify. The removal bar: keep the
  second (also covers a throttle decode), remove the first.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: drop the duplicate sensor row test`
  (tests-only; mutation check on `nvidia_smi_sensor.py`).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-other-09: Two fresh-interpreter tests prove the same laziness

- **Rule or principle:** 9, 5.
- **Where:** [test_hub_store.py:49-62](../../../tests/unit/infrastructure/modelstore/test_hub_store.py#L49-L62)
  and [test_bootstrap.py:540-557](../../../tests/unit/test_bootstrap.py#L540-L557).
- **What is wrong:** both start `python -c` and assert `huggingface_hub`
  is not in `sys.modules`. The first imports only `hub_store`; the second
  imports `bootstrap` (which imports `hub_store`, `bootstrap.py:130`) and
  builds the hub store. The second therefore covers the first.
- **Cost of keeping:** 0.18 s of the 27.9 s suite (a process start), plus
  the duplicate. Measured: `--durations` lists the bootstrap one at 0.44 s
  and the hub one at 0.18 s.
- **Benefit of changing:** -0.18 s (0.6 percent of the fast suite) and 14
  lines.
- **Churn:** 1 commit each.
- **Proof:** sameness. `git grep -n "hub_store" src/crisol/bootstrap.py` shows
  the top-level import; a bootstrap import therefore imports the module the
  first test checks. Also the import-linter contract "huggingface_hub only
  in the hub adapter" covers the static side.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: drop the hub module import subprocess test`
  (tests-only).
- **Expected effect on execution time:** `crisol perf` probe `tests.suite`
  down by about 0.18 s; measured later.
- **Effort:** S.
- **Depends on:** none.

### tests-other-10: Four copies of the "fake is exported" test

- **Rule or principle:** 9.
- **Where:** [test_fake_llm_provider.py:196](../../../tests/unit/infrastructure/fakes/test_fake_llm_provider.py#L196),
  [test_fake_runtime.py:43](../../../tests/unit/infrastructure/fakes/test_fake_runtime.py#L43),
  [test_in_memory_registry.py:89](../../../tests/unit/infrastructure/fakes/test_in_memory_registry.py#L89),
  [test_fake_model_config.py:67-71](../../../tests/unit/infrastructure/fakes/test_fake_model_config.py#L67-L71).
- **What is wrong:** each asserts `"X" in crisol.infrastructure.fakes.__all__`
  (and sometimes identity). Same behavior, four places; the fourth is already
  parametrized by name.
- **Cost of keeping:** one test per new fake, copy-pasted.
- **Benefit of changing:** one parametrized test over the names in
  `__all__`; about -30 lines.
- **Churn:** 1 to 2 commits each.
- **Proof:** sameness, the four bodies read the same attribute; names differ
  only in the exported class.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: one parametrized fakes export test`
  (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-other-11: Wall-clock assertion in a contract test

- **Rule or principle:** 7 (a test that depends on the machine's speed).
- **Where:** [test_gpu_sensor.py:113-125](../../../tests/contracts/test_gpu_sensor.py#L113-L125).
- **What is wrong:** `test_a_read_takes_under_one_second` asserts
  `time.monotonic() - started < 1.0` for four implementations; three are
  fakes or a recorded replay, so the assertion is trivially true there. Only
  the `slow` real `nvidia-smi` case says anything. The bound itself is
  already specified by
  `test_nvidia_smi_sensor.py::test_the_call_waits_less_than_one_second`
  (the runner gets a timeout under 1 s), which does not depend on a clock.
- **Cost of keeping:** a latent flake on a loaded CI runner (nothing seen
  yet); zero signal for three of four implementations.
- **Benefit of changing:** keep it for the real implementation only; no
  flake surface in the fast suite.
- **Churn:** 1 commit.
- **Proof:** `SENSOR_FACTORIES` lists `fake`, `fake-empty`,
  `nvidia-smi-recorded` and others (fast) and `nvidia-smi-real` (slow);
  `git grep -n "monotonic" tests/contracts` gives only this test.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: mark the one-second sensor read test slow-only`
  (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Checked, no finding

- **`CRISOL_*` shell leaks:** `tests/conftest.py` (`isolated_environment`,
  autouse) deletes every `CRISOL_*` variable per test, keeps only
  `CRISOL_BASE_URL` for `slow` tests, and sandboxes `HOME`, `USERPROFILE`,
  `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `APPDATA`,
  `LOCALAPPDATA`. `git grep -n "os.environ\|getenv" src` shows `CRISOL_CONFIG`
  and `XDG_CONFIG_HOME` read at call time in `config/settings.py:185,206`
  (not at import), `perf.py:97-106` (restores what it sets, with a test),
  and `connect.py:253` (passes the sandboxed environ). `test_environment.py`
  and `test_isolation.py` guard it. A `CRISOL_*` variable in the user's shell
  therefore cannot reach a fast test. Slow tests intentionally keep
  `CRISOL_BASE_URL`.
- **Contract tests used by one implementation:** none. Every `*_FACTORIES`
  list has at least two entries (provider 3, registry 2, runtime
  3, model config 2, model store 3, editors 2; hardware and sensor 4 or more).
- **Fixtures:** every file under `tests/fixtures` is referenced by at least
  one test (`git grep -l <name>`: 1 to 82 hits); none is orphaned.
- **Slow and flaky patterns:** the fast suite is 27.88 s for 4992 tests; the
  slowest test is 0.54 s. Real sleeps in fast tests: one, `time.sleep(0.05)`
  inside the poll of tests-other-01. The other real subprocesses
  (`test_install_prereqs.py`, `test_layer_contracts.py`, the two hub tests,
  `test_system.py` git init, `test_runner_stops_a_slow_command`) are each
  under 0.3 s. Live tests use real sleeps (`time.sleep(2)`, polling) but are
  `slow` and not in CI.
- **Config:** `pyproject.toml` pytest, ruff (`select` list, mccabe 8, tidy
  imports), mypy `strict` over `src` and `tests`, and the seven import-linter
  contracts are consistent with CLAUDE.md. The `contract` marker is applied
  (8 `pytestmark` lines) and declared but never selected by the Makefile or
  CI; it is in plan section 11 and costs nothing, so no finding.
  `test_layer_contracts.py::test_real_codebase_satisfies_every_layer_contract`
  runs `lint-imports` that `make check` runs again (0.2 s); kept, because a
  plain `pytest` run would otherwise skip the architecture check.
- **Bootstrap wiring identity tests** (`deps.sleep is time.sleep`,
  `test_bootstrap_perf.py:301,312`, `test_bootstrap_tune.py:407`) are weak
  by nature but pin the only job of `bootstrap.py`; the cost of keeping is
  below the cost of a regression, so rejected (principle 1).
