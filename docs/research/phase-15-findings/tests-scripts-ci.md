# Tests, scripts and CI findings (Phase 15)

Slice: `tests/` (356 files, 272 `test_*.py`), `scripts/` (3 Python tools),
`Makefile`, `.github/workflows/ci.yml`, `install.sh`, `quickstart.sh`.
Method: [../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md). Nothing under `src/` or `tests/` was edited.

Overall: the area is in good shape. CI runs `make check` and nothing else
([ci.yml:21-22](../../../.github/workflows/ci.yml#L21-L22)), so local and CI
gates are the same. `addopts` has `-m 'not slow'`
([pyproject.toml:77](../../../pyproject.toml#L77)) and every test that needs a
GPU, Docker or llama-swap is marked slow (`test_live_*`, `factory.py:70`,
`test_hub_store.py:407`, `test_real_gguf_headers.py:17`); the two unmarked
integration files (`test_connect_end_to_end.py`, `test_tune_flow.py`) run on
fakes. `install.sh`, `quickstart.sh` and `deploy/runtime/install-prereqs.sh`
all have `set -euo pipefail`, and a scan for unquoted `$` found none. No
test asserts on model-generated content (`test_tune_flow.py:16` says so and
the grep for model text found none). An AST scan found 6 tests with no
`assert` or `raises`; all are "does not raise" checks on a validator, which is
the behaviour they specify (see tests-05). Every Makefile target is cited in
docs (`git grep -l -- <target>`: 2 to 9 files each), so no target is dead.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| tests-01 | `HINTS_DIR := $(shell mktemp -d ...)` makes a temp directory on every `make` run | 5 | no | low | S | fix: make the hints directory only in review-hints |
| tests-02 | Eleven CLI test modules each define the same `install` monkeypatch helper | 9 | no | low | M | test: share the CLI install helper |
| tests-03 | About ten `subprocess.run` calls in unit tests have no timeout | 5 | no | low | S | test: add timeouts to subprocess calls |
| tests-04 | The CI job has no `timeout-minutes`, no `permissions` and no `concurrency` | 5 | no | low | S | ci: bound the check job |
| tests-05 | Six "does not raise" tests assert nothing about the result | 5 | no | low | S | test: assert the validator result |
| tests-06 | `make_tools` is defined 13 times and `make_spec` 8 times across test modules | 9 | no | low | none | none (close with reason) |
| tests-07 | One test checks wall-clock time (`< 4`) and one polls with `sleep` | 5 | no | low | S | test: drop the elapsed-time assertion |
| tests-08 | The git test needs the developer's git config to allow an unsigned commit | 5 | no | low | S | test: isolate git config in the dirty test |
| tests-09 | `make mutate-progress`, `perf-tooling` and `design-metrics` call `python3`, the rest call `uv run` | 9 | no | low | S | chore: run the script targets with uv |

Order by value over cost: tests-01, tests-04, tests-03, tests-08, tests-02,
tests-09, tests-07, tests-05.

### tests-01: `HINTS_DIR := $(shell mktemp -d ...)` makes a temp directory on every `make` run

- **Rule or principle:** 5 (a script or build file does one job and leaves
  nothing behind).
- **Where:** [Makefile:68](../../../Makefile#L68), used only at
  [Makefile:73-76](../../../Makefile#L73-L76).
- **What is wrong:** `HINTS_DIR := $(shell mktemp -d 2>/dev/null || echo /tmp)`
  uses `:=`, so GNU make runs `mktemp -d` while it reads the Makefile, for
  every target (`make check`, `make test`, `make -n lint`), not only
  `review-hints`. Nothing removes the directory. If `mktemp` fails the value
  falls back to `/tmp` itself.
- **Cost of keeping:** one empty `/tmp/tmp.XXXXXX` per `make` call, forever.
  Measured below: two `make -n lint` runs left two new directories.
- **Benefit of changing:** no leaked directories; a lazy `=` (or the
  `mktemp` inside the recipe) creates it only for `review-hints`.
- **Churn:** 3 commits on the Makefile since Phase 9.
- **Proof:** `n=$(ls -d /tmp/tmp.* | wc -l); make -n lint >/dev/null; make -n
  lint >/dev/null; ls -d /tmp/tmp.* | wc -l` went from 483 to 485 on the
  review machine.
- **Public surface:** no.
- **Risk:** low; the target only writes a coverage file there.
- **Proposed commit:** `fix: make the hints directory only in review-hints`
  (code-only).
- **Expected effect on execution time:** none (saves one `mktemp` fork per
  `make` call).
- **Effort:** S.
- **Depends on:** none.

### tests-02: Eleven CLI test modules each define the same `install` monkeypatch helper

- **Rule or principle:** 9 (the same job done several ways).
- **Where:** [test_ui.py:35](../../../tests/unit/entrypoints/cli/test_ui.py#L35),
  [test_tune.py:41](../../../tests/unit/entrypoints/cli/test_tune.py#L41),
  [test_bench_eval.py:129](../../../tests/unit/entrypoints/cli/test_bench_eval.py#L129),
  [test_bench.py:149](../../../tests/unit/entrypoints/cli/test_bench.py#L149),
  [test_connect.py:69](../../../tests/unit/entrypoints/cli/test_connect.py#L69),
  [test_doctor.py:139](../../../tests/unit/entrypoints/cli/test_doctor.py#L139),
  [test_model.py:69](../../../tests/unit/entrypoints/cli/test_model.py#L69),
  [test_model_pull.py:84](../../../tests/unit/entrypoints/cli/test_model_pull.py#L84),
  `test_bench_eval_auto.py:86`, `test_chat.py` (2).
- **What is wrong:** each defines `install(monkeypatch, ...)` that builds a
  local `build(settings)` closure, records the settings it got and calls
  `monkeypatch.setattr(<module>, "build_container", build)`. Only the module
  and the container type change. `tests/unit/bootstrap_support.py:15`
  already has `patch_bootstrap`, used 17 times under `entrypoints`, but not
  by these.
- **Cost of keeping:** each new CLI command copies the 15-line helper again;
  a change in how the command builds its container is edited in 11 places.
- **Benefit of changing:** one helper in `cli_support.py` (about 11 x 12
  lines saved) and one place to change.
- **Churn:** `tests/unit/entrypoints/cli` has 96 commits in its history; the
  helpers are touched whenever a command changes its wiring.
- **Proof:** sameness. `test_ui.py:35-60`, `test_tune.py:41-60` and
  `test_bench_eval.py:129-150` differ only in the patched module name, the
  container type and extra fakes passed through. `git grep -n "def install("
  -- tests/unit/entrypoints/cli` lists them.
- **Public surface:** no.
- **Risk:** low; tests only. Extra keyword fakes differ per module, so the
  shared helper takes the patched module and a builder, and each module keeps
  a thin wrapper.
- **Proposed commit:** `test: share the CLI install helper` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### tests-03: About ten `subprocess.run` calls in unit tests have no timeout

- **Rule or principle:** 5, plan section 11 (the suite must not hang).
- **Where:**
  [test_install_prereqs.py:65-165](../../../tests/unit/deploy/test_install_prereqs.py#L65-L165)
  (5 calls),
  [test_bootstrap_facade.py:159](../../../tests/unit/test_bootstrap_facade.py#L159),
  [test_bootstrap.py:558](../../../tests/unit/test_bootstrap.py#L558),
  [test_model_route.py:272](../../../tests/unit/entrypoints/cli/test_model_route.py#L272),
  [test_hub_store.py:59](../../../tests/unit/infrastructure/modelstore/test_hub_store.py#L59),
  [test_system.py:140-145](../../../tests/unit/infrastructure/perf/test_system.py#L140-L145).
- **What is wrong:** `script_support.py:266` passes `timeout=30`, but these
  calls do not, and `pytest-timeout` is not a dependency. A script waiting on
  stdin (the install-prereqs tests run a shell script that can prompt) would
  hang `make check` and the CI job, which has no job timeout either (tests-04).
- **Cost of keeping:** a hang costs the full 6 hours GitHub allows and blocks
  the user until killed by hand.
- **Benefit of changing:** a hang becomes a failure in 30 s.
- **Churn:** 3 commits on `test_install_prereqs.py` and `test_bootstrap_facade.py`.
- **Proof:** absence. `git grep -n "subprocess.run" -- tests/unit` lists 25
  hits; the multi-line scan of `script_support.py` and `test_install_prereqs.py`
  found `timeout` in 1 of 6 calls.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: add timeouts to subprocess calls` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (tests-04 is the same guard at job level).

### tests-04: The CI job has no `timeout-minutes`, no `permissions` and no `concurrency`

- **Rule or principle:** 5.
- **Where:** [ci.yml:12-22](../../../.github/workflows/ci.yml#L12-L22).
- **What is wrong:** the job has the default 360-minute timeout, the default
  token permissions (read and write for repositories created before 2023) and
  no `concurrency` group, so a push to a PR branch while a run is going starts
  a second full run. `actions/checkout@v4` and `astral-sh/setup-uv@v5` are
  pinned by tag, not by commit.
- **Cost of keeping:** a hung test burns six hours of runner time; stale runs
  burn minutes on every force-push.
- **Benefit of changing:** `timeout-minutes: 20`, `permissions: contents: read`
  and `concurrency: {group: ci-${{ github.ref }}, cancel-in-progress: true}`
  are three lines. The suite duration was not measured here; pick the
  limit from `make perf-tooling ARGS=ci`.
- **Churn:** 2 commits on `.github` since 2026-11-01.
- **Proof:** absence. `git grep -n "timeout-minutes\|permissions\|concurrency"
  -- .github` shows no hits.
- **Public surface:** no.
- **Risk:** low. The new timeout must be larger than the longest run.
- **Proposed commit:** `ci: bound the check job` (config-only; neither code
  nor tests).
- **Expected effect on execution time:** none on the suite; less queue time.
- **Effort:** S.
- **Depends on:** none.

### tests-05: Six "does not raise" tests assert nothing about the result

- **Rule or principle:** 5, plan section 11 (a test specifies one behavior).
- **Where:**
  [test_model_runtime.py:94](../../../tests/contracts/test_model_runtime.py#L94),
  [test_continue_merge.py:181](../../../tests/unit/infrastructure/editors/test_continue_merge.py#L181),
  [test_continue_merge.py:193](../../../tests/unit/infrastructure/editors/test_continue_merge.py#L193),
  [test_copilot_merge.py:243](../../../tests/unit/infrastructure/editors/test_copilot_merge.py#L243),
  [test_early_stop.py:341](../../../tests/unit/application/evals/test_early_stop.py#L341),
  [test_results_csv.py:214](../../../tests/unit/application/evals/test_results_csv.py#L214).
- **What is wrong:** each calls a function and ends; the pass condition is
  "no exception". Example: `test_the_same_build_passes_the_check` ends with
  `check_reference_build(frozenset({"b1"}), "b1")`. A validator that did
  nothing at all would pass. The negative twin of each exists (it raises on
  bad input), so the pair does pin the validator, but the contract test at
  `test_model_runtime.py:94` has no twin that shows `unload` of an idle model
  changed nothing: it never checks `running()` afterwards.
- **Cost of keeping:** low; a mutant that makes the validator always return
  would be killed by the negative test, not these.
- **Benefit of changing:** the contract test gains a real check
  (`running()` is unchanged after the call); the others may stay.
- **Churn:** each file 1 to 3 commits since v0.9.0.
- **Proof:** sameness of pattern. AST scan: `python3 -c` walking `tests/` for
  `test_*` functions without `Assert`, `raises` or `assert_` finds exactly
  these 6 (the script is in the review log, not kept).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: assert the runtime state after an idle unload`
  (tests-only; the other five are left, and noted as closed).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-06: `make_tools` is defined 13 times and `make_spec` 8 times across test modules

- **Rule or principle:** 9.
- **Where:** `git grep -n "def make_tools\|def make_spec" -- tests`: for
  example [test_perf_run.py:70](../../../tests/unit/entrypoints/cli/test_perf_run.py#L70),
  [test_tune_run.py:91](../../../tests/unit/entrypoints/cli/test_tune_run.py#L91),
  [test_model_catalog.py:22](../../../tests/unit/application/test_model_catalog.py#L22),
  [test_model_pull.py:134](../../../tests/unit/application/test_model_pull.py#L134).
- **What is wrong:** same names, different bodies. Each builds a different
  `*Tools` dataclass (`TuneTools`, `PerfTools`, `RemoveTools`) from different
  fakes, and each `make_spec` builds a `ModelSpec` with different defaults.
- **Cost of keeping:** none beyond the name collision; merging would couple
  unrelated tests to one shared signature.
- **Benefit of changing:** none that outweighs that coupling.
- **Churn:** n/a.
- **Proof:** sameness checked and rejected. `test_models.py:30`,
  `test_yaml_writer.py:52` and `test_model_remove.py:69` all build a
  `ModelSpec` but pass different required fields and defaults, and the
  `*Tools` factories build different types.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** none (close with reason: same name, different
  behavior).
- **Expected effect on execution time:** none.
- **Effort:** none.
- **Depends on:** none.

### tests-07: One test checks wall-clock time and one polls with `sleep`

- **Rule or principle:** 5 (no flaky time patterns).
- **Where:**
  [test_perf_tooling.py:870-879](../../../tests/unit/scripts/test_perf_tooling.py#L870-L879),
  [test_perf_tooling.py:235-241](../../../tests/unit/scripts/test_perf_tooling.py#L235-L241).
- **What is wrong:** `test_the_runner_stops_a_slow_command_with_code_124`
  starts `sleep 5` with a 0.1 s cap and asserts `elapsed < 4`. On a loaded
  machine (the suite runs next to `nice -n 19` mutation jobs) the margin of
  3.9 s is large, but it is still a real-time assertion. The helper at line
  235 polls `os.kill(pid, 0)` every 20 ms for up to 2 s.
- **Cost of keeping:** a small chance of a false failure under load; each run
  costs about 0.1 s.
- **Benefit of changing:** `returncode == 124` and `stdout == ""` already show
  the command was cut; the elapsed check adds little. Dropping it removes the
  only wall-clock assertion in `tests/`.
- **Churn:** `test_perf_tooling.py` has 4 commits since Phase 10.
- **Proof:** `git grep -n "time.monotonic\|time.sleep" -- tests/unit` lists a few
  lines, in this file; the other hits are `time.sleep` identity checks in
  `test_bootstrap_*` (no wait).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: drop the elapsed-time assertion` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### tests-08: The git test needs the developer's git config to allow an unsigned commit

- **Rule or principle:** 5, and the isolation in `tests/conftest.py`.
- **Where:**
  [test_system.py:136-146](../../../tests/unit/infrastructure/perf/test_system.py#L136-L146).
- **What is wrong:** the test runs `git init` and `git commit` in a temp
  directory. It sets the author with `-c user.name=t -c user.email=...`, but
  not `commit.gpgsign=false`. `conftest.py` moves `HOME` and the XDG folders
  under `tmp_path`, so a global `commit.gpgsign=true` is hidden, but the
  system file `/etc/gitconfig` and `GIT_CONFIG_*` variables are not. Also
  `git init` on a CI image reads `init.defaultBranch` hints.
- **Cost of keeping:** a possible, environment-specific failure that is hard
  to read.
- **Benefit of changing:** adding `-c commit.gpgsign=false` and
  `GIT_CONFIG_NOSYSTEM=1` closes it.
- **Churn:** 1 commit.
- **Proof:** absence. `git grep -n "gpgsign\|GIT_CONFIG" -- tests` shows no
  hits.
- **Public surface:** no.
- **Risk:** low. This is a hardening, not a seen failure.
- **Proposed commit:** `test: isolate git config in the dirty test`
  (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** tests-03 (same lines).

### tests-09: `make mutate-progress`, `perf-tooling` and `design-metrics` call `python3`, the rest call `uv run`

- **Rule or principle:** 9.
- **Where:** [Makefile:56](../../../Makefile#L56),
  [Makefile:96](../../../Makefile#L96),
  [Makefile:104](../../../Makefile#L104).
- **What is wrong:** every other target runs `uv run ...`, which uses the
  locked environment and Python 3.12. These three use the system `python3`,
  whatever version it is. The scripts are said to import only the standard library
  (not verified here), so they work today, but a system Python older
  than 3.12 would break them on a `X | Y` type or `match` and give an error
  unrelated to the project.
- **Cost of keeping:** an unclear failure on a machine whose `python3` is
  old; two ways to launch Python in one file.
- **Benefit of changing:** `uv run python scripts/...` gives one interpreter.
  The scripts are launched from a bare `python3` so they stay usable without
  the environment synced; if the owner wants that, close this finding.
- **Churn:** 3 commits on the Makefile.
- **Proof:** `grep -n "python3\|uv run" Makefile`: 3 hits of `python3`, 10 of
  `uv run`.
- **Public surface:** no (developer tooling, documented in `docs/`).
- **Risk:** low; closes cleanly if the bare-`python3` choice was deliberate.
- **Proposed commit:** `chore: run the script targets with uv` (code-only).
- **Expected effect on execution time:** none (a few tens of ms for `uv run`).
- **Effort:** S.
- **Depends on:** none.
