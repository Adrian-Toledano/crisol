# Docs, config keys and dependencies findings

Reader scope: `docs/**`, `config/**`, `deploy/**`, `pyproject.toml`,
`uv.lock`, `.github/`. Method: [../phase-9-method.md](../phase-9-method.md).
Template: [README.md](README.md). Read at the head of `phase-9` (version
0.8.1). Nothing was edited except this file. No `design.csv` figure exists
yet, so "benefit" is given as lines, files, pages or packages. Time effect is
"none" for every finding here (docs and metadata do not run); the one
exception is noted where it applies.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| deps-01 | `fastapi` and `uvicorn` are unused (proof for slots 185-186) | 5, 8 | no | low | S | `chore(deps): drop fastapi and uvicorn` |
| deps-02 | `openai` dev dependency has no importer | 5, 8 | no | low | S | `chore(deps): drop the unused openai dev dependency` |
| deps-03 | `pytest-cov` dev dependency is never run | 5, 8 | no | low | S | `chore(deps): drop pytest-cov` |
| deps-04 | `huggingface-hub` in the dev group feeds one skipped slow test | 8 | no | medium | S | `chore(deps): keep huggingface-hub out of the dev group` |
| deps-05 | `psutil` is used once, for total RAM | 5, 8 | no | medium | M | `refactor: read total RAM from the standard library` |
| docs-01 | `runtime.md` repeats the editor guide | 9 | no | low | S | `docs: runtime.md points to editor.md for connect` |
| docs-02 | The `doctor` check table lives in four places | 9 | no | low | M | `docs: one home for the doctor check table` |
| docs-03 | README Architecture repeats `architecture.md` | 9 | no | low | S | `docs: README architecture section points to architecture.md` |
| docs-04 | README Usage cells repeat `runtime.md` and `editor.md` | 9, 7 | no | low | M | `docs: README command table, one line per command` |
| docs-05 | Stale status blocks and numbers | 9 | no | low | S | `docs: refresh status in README and architecture.md` |
| docs-06 | `architecture.md` lacks `perf` and keeps loop text | 9, 6 | no | low | S | `docs: architecture.md lists perf, drops the loop recipe` |
| docs-07 | Reflection-loop leftovers in live docs | 6 | no | low | S | `docs: remove reflection-loop leftovers` |
| docs-08 | Plan folder structure lists files that do not exist | 6 | no | low | S | `docs: remove the plan's "[P2, deferred]" folder-structure items` |
| docs-09 | Plan §6 and §7 copy `pyproject.toml` and `deploy/` | 9 | no | low | S | `docs: plan points to pyproject.toml and deploy/ files` |
| docs-10 | Plan §8 ADR table lists ADRs never written | 6 | no | low | S | `docs: plan ADR table lists only the ADRs that exist` |
| docs-11 | `plan.md` is 2916 lines, 57 percent of it released phases | 5 | no | medium | M | `docs: archive released phases of the plan` |
| docs-12 | `salvage.md` was never filled in | 6 | no | low | S | `docs: drop salvage.md and plan section 1` |
| cfg-01 | `CRISOL_CONFIG` is read but documented nowhere | 9, 10 | yes | low | S | `docs: document CRISOL_CONFIG` |
| cfg-02 | Roles `code` and `critic` have no consumer | 6 | yes | high | M | decided at the gate |
| cfg-03 | `pyproject.toml` text still names the loop and a sandbox | 6 | no | low | S | `chore: package description and slow-marker text` |
| cfg-04 | CI triggers on a `dev` branch that does not exist | 6 | no | low | S | `ci: drop the dev branch trigger` |

Checked and clean (no finding): every key of `config/crisol.example.yaml`
(16 settings keys plus `HF_TOKEN`) is read by `Settings` and appears in the
example; every `Settings` field is read outside `settings.py` (`git grep -n
"settings\.<key>"`: 1 to 29 hits each, `tune_dir` the lowest with 1 and 5
test hits); every `models.yaml` entry key in `ENTRY_KEYS`
(`yaml_registry.py:51-64`) and every `config/tune/` and `config/bench/` key
is read (`TOP_KEYS`, `FACTOR_KEYS`, ... in `experiment_file.py`,
`bench_cases.py`); `config/bench/*/ATTRIBUTION.md` and licenses are required
by the copied data sets; `docs/examples/models-moe.yaml` is loaded by a test
(`tests/unit/infrastructure/registry/test_yaml_registry.py:716`); all 40
`--option` names under `src/crisol/entrypoints` appear in README, runtime.md
or editor.md (script over `git grep -ohE '"--[a-z][a-z-]+'`). `--role` and
`--command` have no literal in `tests/` but both are documented
(`runtime.md:293`, `runtime.md:1002`). `deploy/runtime/` has no leftovers
(`compose.yaml`, `.env.example`, `llama-swap.yaml` all carry only live keys;
`install-prereqs.sh` is referenced by README and the Makefile). Dependency
tree: depth 4 at most (typer, pydantic-settings, fastapi); typer pulls
`pydantic` itself, so `pydantic` stays whatever else changes; pins are lower
bounds with `uv.lock` committed and CI runs `uv sync --locked`, which is the
right setup.

## Dependencies

### deps-01: `fastapi` and `uvicorn` are unused (proof for slots 185 and 186)

- **Rule or principle:** 8 (no dependency hell), 5; plan Phase 9 slots
  185-186; ADR-0034 and ADR-0022 (server deferred).
- **Where:** [pyproject.toml:15-16](../../../pyproject.toml#L15-L16),
  [pyproject.toml:104](../../../pyproject.toml#L104),
  [pyproject.toml:112](../../../pyproject.toml#L112) (the two names in
  import-linter contracts), `uv.lock` entries `fastapi` 0.166.0 and `uvicorn`
  0.56.0.
- **What is wrong:** both are core dependencies, `"fastapi>=0.111"` and
  `"uvicorn>=0.30"`, for a server that is not built. The plan's own §6 comment
  says "server (deferred, ADR-0022); kept in core to avoid extras complexity".
- **Cost of keeping:** every `uv sync` installs 5 packages nobody imports:
  `fastapi`, `starlette`, `opentelemetry-api`, `uvicorn`, `click`. The core
  closure is 28 packages; without these two it is 23 (computed from the
  `uv.lock` dependency graph).
- **Benefit of changing:** 2 direct dependencies and 5 locked packages fewer
  (about 18 percent of the core closure); the `fastapi` names leave two
  import-linter contracts.
- **Churn:** `pyproject.toml` 26 commits; the two lines were last touched in
  the first commits.
- **Proof:** `git grep -nE "^\s*(import|from) (fastapi|uvicorn)\b" -- src
  tests scripts`: no hits. `git grep -niE "fastapi|uvicorn" -- . ':!uv.lock'
  ':!docs/plan.md'`: hits only in `pyproject.toml` (the two dependency lines
  and the two contract names), `docs/adr/0007-synchronous-core.md:13`,
  `docs/adr/0034-drop-the-reflection-loop.md:34`, `docs/backlog.md:97`,
  `docs/research/backlog-review.md:95,145`,
  `docs/research/phase-5b-tool-loop.md:49` (all prose). No hit in
  `Makefile`, `deploy/`, `.github/`, `config/`. `uvicorn` has no CLI use
  (`deploy/` runs no server). Order note: the contract names must go in the
  same commit as the dependency, or before it (slot 186 before 185),
  because `make imports` names a package that would no longer be installed;
  run `make imports` to confirm.
- **Public surface:** no (not an option, key, header or command).
- **Risk:** low: nothing imports them; `make check` proves it.
- **Proposed commit:** `chore(deps): drop fastapi and uvicorn`, plus slot 186
  folded in or ordered first; config-only (no `src/`, no tests).
- **Expected effect on execution time:** `uv sync` only; no `crisol perf`
  probe moves (neither is imported at start-up).
- **Effort:** S.
- **Depends on:** none (docs-09 edits the plan's §6 copy of the same lines).

### deps-02: `openai` dev dependency has no importer

- **Rule or principle:** 8, 5.
- **Where:** [pyproject.toml:37](../../../pyproject.toml#L37).
- **What is wrong:** `"openai>=1.30"` sits in the dev group. Its only reason
  (plan §3 "`httpx` ... not the `openai` SDK at runtime ... The SDK is a dev
  dependency, used only to prove compatibility"; commit 44 "compatibility test
  using the official openai client against TestClient") belongs to the
  deferred server, and that test was never written.
- **Cost of keeping:** 3 locked packages every dev and CI sync installs
  (`openai`, `jiter`, `sniffio`), one more version to bump.
- **Benefit of changing:** 1 dev dependency and 3 packages fewer.
- **Churn:** same as deps-01.
- **Proof:** `git grep -nE "^\s*(import|from) openai\b" -- src tests scripts`:
  no hits; `git grep -n "openai" -- tests pyproject.toml Makefile scripts`
  (without `openai_compat`): only `pyproject.toml:37` and `provider: openai`
  strings in golden Continue files (a YAML value, not the library).
  Plan §3 line 52 and commit 44 (line 464, "deferred") are the only reasons
  on record.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `chore(deps): drop the unused openai dev dependency`,
  config-only.
- **Expected effect on execution time:** none (CI `uv sync` a little faster).
- **Effort:** S.
- **Depends on:** none (docs-09 removes the plan's copy).

### deps-03: `pytest-cov` dev dependency is never run

- **Rule or principle:** 8, 5.
- **Where:** [pyproject.toml:30](../../../pyproject.toml#L30),
  [pyproject.toml:90-92](../../../pyproject.toml#L90-L92) (`[tool.coverage.run]`).
- **What is wrong:** the plugin is installed, but no command uses `--cov`.
  Coverage is measured by `make review-hints`, which uses a throwaway
  `uv run --isolated --frozen --with coverage coverage run ...`
  (`Makefile:62-65`), as the plan says tools do.
- **Cost of keeping:** 2 locked packages (`pytest-cov`, `coverage`) in every
  dev sync and an unused pin.
- **Benefit of changing:** 1 dependency and 2 packages fewer.
- **Churn:** `pyproject.toml` 26.
- **Proof:** `git grep -nE "pytest-cov|\-\-cov\b|pytest --cov" -- .
  ':!uv.lock'`: hits `pyproject.toml:30`, `docs/plan.md:1773` (a list of
  "existing tools considered") and `docs/plan.md:2576` (the §6 copy). Not in
  `Makefile`, `.github/workflows/ci.yml`, `pyproject.toml` `addopts`. The
  `[tool.coverage.run]` table is read by the `coverage` tool itself and stays.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `chore(deps): drop pytest-cov`, config-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### deps-04: `huggingface-hub` in the dev group feeds one skipped slow test

- **Rule or principle:** 8, 6.
- **Where:** [pyproject.toml:38](../../../pyproject.toml#L38) (dev group),
  [pyproject.toml:24](../../../pyproject.toml#L24) (the `hf` extra, same pin),
  [tests/unit/infrastructure/modelstore/test_hub_store.py:389-413](../../../tests/unit/infrastructure/modelstore/test_hub_store.py#L389-L413).
- **What is wrong:** the dev group installs `huggingface-hub>=2.8,<3` so one
  `@pytest.mark.slow` test can use the real library. Every other hub test uses
  a fake module (`tests/contracts/hub_model_store_support.py`). The slow test
  calls `pytest.importorskip("huggingface_hub")`, so it would skip without
  it. The same constraint string is written twice (extra and dev group).
- **Cost of keeping:** 10 locked packages in every dev and CI sync that the
  fast suite never loads: `huggingface-hub`, `filelock`, `fsspec`, `hf-xet`,
  `httpcore2`, `httpx2`, `httpx2-jsfetch`, `packaging`, `tqdm`, `truststore`
  (computed from `uv.lock`). `hf-xet` is a compiled wheel.
- **Benefit of changing:** 1 dev dependency and 10 packages fewer in the
  default sync; the slow test would run with `uv run --extra hf pytest -m
  slow`. The pin is written once.
- **Churn:** `pyproject.toml` 26.
- **Proof:** `git grep -n "huggingface_hub" -- src tests`: one import site in
  `src` (`hub_store.py`, lazy), tests only name it in docstrings of the fake
  and in `importorskip` (`test_hub_store.py`); no fast test imports the real
  library. `Makefile` and CI run `-m 'not slow'` (`addopts`).
- **Public surface:** no.
- **Risk:** medium: the owner's habit for the slow suite changes, and the
  import-linter contract `huggingface_hub only in the hub adapter`
  (`pyproject.toml:146-155`) names an external package that would not be
  installed in the default sync; run `make imports` to confirm it still
  passes. This is the user's choice (it trades dev convenience for sync size).
- **Proposed commit:** `chore(deps): keep huggingface-hub out of the dev
  group`, config-only, only if the user approves.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### deps-05: `psutil` is used once, for total RAM

- **Rule or principle:** 8, 5; plan §6 names `psutil`, so removing it needs
  the user's say and an ADR first (plan "ADRs" note).
- **Where:** [nvidia_smi.py:14](../../../src/crisol/infrastructure/hardware/nvidia_smi.py#L14),
  [nvidia_smi.py:207-215](../../../src/crisol/infrastructure/hardware/nvidia_smi.py#L207-L215),
  [pyproject.toml:14](../../../pyproject.toml#L14),
  [pyproject.toml:35](../../../pyproject.toml#L35) (`types-psutil`).
- **What is wrong:** one call, `psutil.virtual_memory().total // bytes_per_mb`,
  inside `psutil_ram_total_mb()`. The target machine is Linux only (backlog:
  "Windows/macOS deploy artifacts. The single target machine is Linux");
  `os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")` gives the same
  figure with the standard library on Linux and macOS.
- **Cost of keeping:** 2 pins (`psutil`, `types-psutil`) and a compiled wheel
  for one number; one more name in the fan-in list of third-party imports.
- **Benefit of changing:** 2 dependencies fewer, no transitive packages
  (`psutil` has none in `uv.lock`).
- **Churn:** `nvidia_smi.py`: not counted here; `pyproject.toml` 26.
- **Proof:** `git grep -n "psutil" -- src`: 6 hits, all in `nvidia_smi.py`;
  `git grep -nE "^\s*(import|from) psutil\b" -- tests`: 1 test file
  patches it. No other module, script or doc uses it.
- **Public surface:** no.
- **Risk:** medium: behavior must be equal on the target machine, and a
  test that patches `psutil` changes; the plan names the dependency.
- **Proposed commit:** `refactor: read total RAM from the standard library`
  (code-only), then `chore(deps): drop psutil` (config-only), two commits.
  Only if the user approves; otherwise close as "kept".
- **Expected effect on execution time:** none measurable
  (`import psutil` is lazy through the hardware adapter; confirm with
  `cli.imports` before and after).
- **Effort:** M.
- **Depends on:** none.

## Docs

### docs-01: `runtime.md` repeats the editor guide

- **Rule or principle:** 9 (docs count), 5.
- **Where:** [runtime.md:341-477](../../runtime.md#L341-L477) and
  [editor.md:42-117](../../editor.md#L42-L117).
- **What is wrong:** "Connect VS Code (Continue)" and "(Copilot Chat)" in
  `runtime.md` (137 lines) say again what `editor.md` sections 2 and 3 say:
  `--model/-m` and `--presets`, the backup name
  `config.yaml.bak-<YYYYMMDD-HHMMSS>` with `-1`, `-2`, the check before the
  atomic `os.replace`, JSONC refused, comments lost in Continue YAML, the
  race window, symlinks, profiles. `runtime.md:344` already says "The full
  guide ... is docs/editor.md". Compare `runtime.md:373-395` with
  `editor.md:88-110`: same list, same words in places. The two copies already
  differ: `runtime.md:432-433` has `--editor insiders` and the default
  folder text that `editor.md:81-86` has in a table.
- **Cost of keeping:** a change to `--write` behavior (backlog notes the
  Windows path, VS Code profiles) must be edited twice; `runtime.md` has 57
  commits, `editor.md` 9.
- **Benefit of changing:** about 120 lines fewer in `runtime.md` (1121 to
  about 1000) and one home for the `--write` rules.
- **Churn:** `runtime.md` 57 commits, `editor.md` 9.
- **Proof:** side by side above. `git grep -n "Connect VS Code"` shows
  `runtime.md:341,398` and `README.md` links; no test reads these headings
  (`git grep -n "Connect VS Code" -- tests src`: no hits).
- **Public surface:** no.
- **Risk:** low (docs only); check inbound links to `runtime.md#connect-vs-code-continue`
  with `git grep -n "runtime.md#connect" -- .`.
- **Proposed commit:** `docs: runtime.md points to editor.md for connect`,
  docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### docs-02: The `doctor` check table lives in four places

- **Rule or principle:** 9.
- **Where:** [README.md:348-372](../../../README.md#L348-L372) (Troubleshooting,
  19 rows with fix), [runtime.md:490-530](../../runtime.md#L490-L530)
  ("How `doctor` relates", 14 rows), [editor.md:174-203](../../editor.md#L174-L203)
  (6 editor rows), [plan.md:2744-2772](../../plan.md#L2744-L2772) (decision
  table, 25 rows).
- **What is wrong:** the same checks (name, status, condition) written four
  times in four wordings. The plan copy still has "(planned, not
  implemented)" rows (VRAM headroom, GPU visible, Idle state) that
  `runtime.md:528` also repeats in prose. `runtime.md:492` says "fourteen
  checks"; the code has 18 `name = ...` check labels
  (`git grep -nE '^\s+name = "' -- src/crisol/application/doctor`; two are
  base classes or the deep-skipped label, so the doc count is about right but
  nobody can verify it by reading).
- **Cost of keeping:** adding a check (a typical change: files per change is
  at least 5 with these tables) means editing README, runtime.md, editor.md,
  and plan §7, and `editor.md` and the README rows already disagree on
  wording ("FAIL on a 401" in `runtime.md:504` also says "WARN when nothing
  answers").
- **Benefit of changing:** one table (README fix hints are the useful part,
  `runtime.md` has the "looks at" column): about 70 lines fewer and one place
  per new check.
- **Churn:** README 62 commits, `runtime.md` 57, plan 68.
- **Proof:** the four ranges above, side by side; no test reads any of them
  (`git grep -n "How .doctor. relates" -- tests src`: no hits).
- **Public surface:** no (the table is prose; the check names in `--json` are
  not changed).
- **Risk:** low; keep `runtime.md` as the home (it has the full list and the
  "looks at" column) and add the Fix column from README.
- **Proposed commit:** `docs: one home for the doctor check table`,
  docs-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** docs-09 (the plan's copy goes with it), docs-01.

### docs-03: README Architecture repeats `architecture.md`

- **Rule or principle:** 9; backlog item "README rework: move details out"
  (backlog.md, README is 558 lines).
- **Where:** [README.md:396-558](../../../README.md#L396-L558) and
  [architecture.md:8-43](../../architecture.md#L8-L43).
- **What is wrong:** the `Layers` mermaid diagram and its legend are the same
  in both ("only the arrows that carry the rule are drawn: `entrypoints` and
  `bootstrap` also import `domain` and `config`... `application` and
  `infrastructure` never import each other"). README then adds four more
  diagrams (ports and adapters, adapters and what they reach, Open WebUI and
  Compose, one `crisol chat` call). They describe v0.3 (the port list in the
  diagram `LLMProvider, ModelRegistry, ModelRuntime, HardwareDetector,
  ModelConfigSource, ModelStore` omits `EditorIntegration` and `GpuSensor`,
  which `architecture.md:97,98` lists).
- **Cost of keeping:** 163 README lines that go stale on every phase; the port
  list is already stale (two ports missing).
- **Benefit of changing:** README 558 to about 400 lines; one home for the
  layers.
- **Churn:** README 62, `architecture.md` 24.
- **Proof:** both files read; `README.md:396-423` against
  `architecture.md:8-43`. `git grep -n "README.md#architecture\|#two-sides\|#one-crisol-chat-call" -- .`
  to confirm no inbound anchor (run before the commit).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: README architecture section points to architecture.md`,
  docs-only (move the four diagrams, drop the repeated one).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### docs-04: README Usage cells repeat `runtime.md` and `editor.md`

- **Rule or principle:** 9, 7 (readability: the first screen should explain).
- **Where:** [README.md:308-331](../../../README.md#L308-L331), the longest
  cells at lines 329 (995 characters), 328 (668), 317 (510), 314 (507).
- **What is wrong:** each table row restates the option semantics: the
  `connect copilot --write` cell lists JSONC refusal, the backup name,
  placeholder models, atomic swap; that text is `editor.md:65-117`. The
  `model` and `bench eval` cells repeat `runtime.md:268-340` and `:699-756`.
  `--help` is the source for options (the method treats its text as public
  surface).
- **Cost of keeping:** an option change edits README, a section of
  `runtime.md` or `editor.md`, and the `--help` string (3 places).
- **Benefit of changing:** the table fits one screen: one line per command with
  a link to its home; about 25 cells shrink from 300 characters on average to
  100.
- **Churn:** README 62 commits.
- **Proof:** compare `README.md:329` with `editor.md:65-117`, `README.md:314`
  with `runtime.md:699-710`; no test reads the README table
  (`git grep -n "README" -- tests`: only a link check if any; run it before
  the commit).
- **Public surface:** no (docs; `--help` text untouched).
- **Risk:** low.
- **Proposed commit:** `docs: README command table, one line per command`,
  docs-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** docs-03 (same file, avoid conflicts), docs-01.

### docs-05: Stale status blocks and numbers

- **Rule or principle:** 9 (one home for the status: CHANGELOG and tags).
- **Where:** [README.md:8-43](../../../README.md#L8-L43),
  [architecture.md:3-5](../../architecture.md#L3-L5),
  [README.md:152-156](../../../README.md#L152-L156),
  [runtime.md:7-16](../../runtime.md#L7-L16),
  [backlog.md:208](../../backlog.md#L208).
- **What is wrong:** README says "Status: v0.6.1 is prepared ... v0.6.0 is
  released" and `architecture.md:3` repeats it; the last tag is `v0.8.1`
  (`git tag`; `pyproject.toml:3` is 0.8.1; `CHANGELOG.md:10`). README quickstart
  quotes `crisol --help` 1.0 s (2026-12-13) while `docs/perf-baseline.md` and
  `CHANGELOG.md:14-17` measure 0.51 s and then 0.26 s: two different numbers
  for one fact. `backlog.md:208` still says "Draft plan ... Phase 10, commits
  207-239", the plan says 207-246 and Phase 10 is released.
- **Cost of keeping:** readers get a wrong status on the first screen; the same
  sentences are edited at every release (the status paragraph has been edited
  in most of the 62 README commits).
- **Benefit of changing:** the first screen of README is true; the release
  note stays in CHANGELOG only. About 35 lines fewer.
- **Churn:** README 62, `architecture.md` 24.
- **Proof:** `git grep -nE "is prepared|v0\.6\.1" -- README.md
  docs/architecture.md`: `README.md:8`, `architecture.md:3`;
  `git tag | tail -3`: `v0.8.0`, `v0.8.1`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: refresh status in README and architecture.md`,
  docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** docs-03, docs-04 (same file).

### docs-06: `architecture.md` lacks `perf` and keeps the loop recipe

- **Rule or principle:** 9, 6.
- **Where:** [architecture.md:45-106](../../architecture.md#L45-L106),
  [architecture.md:283-285](../../architecture.md#L283-L285).
- **What is wrong:** "What exists today" has no row for `crisol perf`, the
  `application/perf/` package or `scripts/perf_tooling.py` (Phase 10, v0.8.0):
  `grep -c perf docs/architecture.md` is 0. The last section "Later phases"
  says "A new loop stage, a new stop policy and a new doctor check get their
  recipes when their extension points exist (Phases 1 and 2)"; Phase 2 is
  dropped (ADR-0034) and the doctor check has no recipe.
- **Cost of keeping:** the "where is it" table is the entry point for a new
  reader; a whole command group is missing from it.
- **Benefit of changing:** the table is complete; the recipe text matches the
  project.
- **Churn:** `architecture.md` 24.
- **Proof:** `git grep -c "perf" -- docs/architecture.md`: 0;
  `ls src/crisol/application/perf`; ADR-0034 status.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: architecture.md lists perf, drops the loop
  recipe`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** docs-05 (same lines 3-5).

### docs-07: Reflection-loop leftovers in live docs

- **Rule or principle:** 6; plan Phase 9 list "docs that describe removed
  things".
- **Where:** [runtime.md:196-198](../../runtime.md#L196-L198)
  ("`loop eval` will do the same once it exists"),
  [README.md:20](../../../README.md#L20),
  [README.md:261](../../../README.md#L261),
  [README.md:333](../../../README.md#L333),
  [README.md:431-433](../../../README.md#L431-L433),
  [architecture.md:105-106](../../architecture.md#L105-L106),
  [backlog.md:94-99](../../backlog.md#L94-L99),
  [architecture.md:284](../../architecture.md#L284) (see docs-06).
- **What is wrong:** `runtime.md:197` promises behavior for a command that
  does not exist and will not (ADR-0034). README says "dropped (ADR-0034)" in
  four places and "deferred (ADR-0022)" in two. `backlog.md:97-99` says
  "`fastapi` and `uvicorn` are dropped by a fixed Phase 9 commit (185)", true
  until deps-01 lands, then stale.
- **Cost of keeping:** each mention is a sentence a reader has to check against
  the ADR; one of them (`runtime.md:197`) is a false promise.
- **Benefit of changing:** one statement of "dropped or deferred" in
  `architecture.md` ("Not built", line 105) and ADR-0034; the rest removed.
- **Churn:** README 62, `runtime.md` 57.
- **Proof:** `git grep -nEi "loop eval|loop run|reflection loop|crisol server"
  -- README.md docs/runtime.md docs/architecture.md docs/editor.md docs/dod.md
  docs/open-questions.md`: the lines listed; `git grep -n "loop" -- src`
  shows no `crisol loop` command (CLI paths from `main.py`).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: remove reflection-loop leftovers`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** docs-03, docs-05, docs-06 (same files).

### docs-08: Plan folder structure lists files that do not exist

- **Rule or principle:** 6; plan slot 201.
- **Where:** [plan.md:106-108](../../plan.md#L106-L108),
  [plan.md:115](../../plan.md#L115), [plan.md:124](../../plan.md#L124),
  [plan.md:134-136](../../plan.md#L134-L136),
  [plan.md:145](../../plan.md#L145), [plan.md:148-151](../../plan.md#L148-L151),
  [plan.md:156-157](../../plan.md#L156-L157),
  [plan.md:160-161](../../plan.md#L160-L161),
  [plan.md:170-173](../../plan.md#L170-L173), and
  [plan.md:98](../../plan.md#L98) (`.pre-commit-config.yaml`).
- **What is wrong:** the tree still lists the three prompt templates, the
  systemd unit, `evals/tasks.yaml`, `domain/loop.py`, `domain/sandbox.py`,
  `domain/tools.py`, `loop/` engine and stages, `doctor/hardware_checks.py`,
  `InMemoryRunStore`, `sandbox/docker_runner.py`,
  `storage/sqlite_run_store.py`, `cli/loop.py`, `cli/server.py` and
  `http/app.py`; and a `.pre-commit-config.yaml` marked `[P0]` that was never
  created. About 22 lines of 92 in the section.
- **Cost of keeping:** the tree reads as a map of the repo but 22 entries lead
  nowhere; the plan is the source of truth per CLAUDE.md.
- **Benefit of changing:** about 22 lines fewer; the tree matches `git ls-files`.
- **Churn:** plan 68 commits.
- **Proof:** `ls` checks (all MISSING): `.pre-commit-config.yaml`,
  `src/crisol/domain/tools.py`, `src/crisol/application/doctor/hardware_checks.py`,
  `evals/`, `config/prompts/`, `src/crisol/entrypoints/http/`,
  `src/crisol/infrastructure/sandbox/`, `src/crisol/infrastructure/fakes/run_store.py`;
  `git ls-files | grep -E "loop|sandbox|sqlite_run_store|prompts/|crisol-server"`:
  no source hit.
- **Public surface:** no.
- **Risk:** low (the plan's Phase 9 lists this as slot 201).
- **Proposed commit:** `docs: remove the plan's "[P2, deferred]" folder-structure items`,
  docs-only. Phase 8 and the server stay as notes (out of scope: mark, do not
  remove): keep one line "deferred: server (ADR-0022)".
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** docs-11 if the section moves to the archive.

### docs-09: Plan §6 and §7 copy `pyproject.toml` and `deploy/` files

- **Rule or principle:** 9 (a second copy that must change with the first).
- **Where:** [plan.md:2547-2656](../../plan.md#L2547-L2656) (110 lines),
  [plan.md:2666-2720](../../plan.md#L2666-L2720) (compose and llama-swap YAML).
- **What is wrong:** §6 pastes a full `pyproject.toml` that is already wrong:
  `version = "0.1.0"` (real 0.8.1), `line-length = 100` (real 79: CLAUDE.md
  says 79), no `hf` extra, no `openai`-free dev list, no `[tool.mutmut]`,
  `E203`, `unmatched_ignore_imports_alerting`, or the `huggingface_hub` and
  `No ML training stacks` contracts. §7 pastes compose and llama-swap YAML that
  `deploy/runtime/` (generated by `crisol model apply`) now owns.
- **Cost of keeping:** a reader who trusts the source of truth gets a wrong
  line length and an old dependency list; every dependency change (deps-01 to
  deps-05) needs a second edit in the plan.
- **Benefit of changing:** about 160 lines fewer; one home per fact (the file
  itself).
- **Churn:** plan 68.
- **Proof:** side by side: `plan.md` §6 block (`line-length = 100`) against
  `pyproject.toml:49` (`line-length = 79`); `plan.md:2554` against
  `pyproject.toml:3`. `deploy/runtime/llama-swap.yaml:1-2` says "Generated
  from config/models.yaml ... do not edit".
- **Public surface:** no.
- **Risk:** low; keep the prose rules (lower bounds only, versions pinned by
  `uv.lock`) and link to the files.
- **Proposed commit:** `docs: plan points to pyproject.toml and deploy/ files`,
  docs-only (slot 202).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** deps-01, deps-02, deps-03 (so the plan is edited once).

### docs-10: Plan §8 ADR table lists ADRs never written

- **Rule or principle:** 6.
- **Where:** [plan.md:2775-2806](../../plan.md#L2775-L2806).
- **What is wrong:** the table promises ADR-0009 to 0014 and 0016, including
  three about removed things: 0011 "Reflection loop as virtual models", 0013
  "SQLite via stdlib for runs", 0016 "Docker sandbox for generated code".
  `ls docs/adr` has no 0009-0014, 0016, 0019-0020 is present but not in the
  table; 0030-0034 and 0036 are not in the table either (the table ends at
  0029 and 0035). 0012 says the `openai` SDK is a dev dependency (see deps-02).
- **Cost of keeping:** the plan reads as an ADR index; it lists 7 ADRs that do
  not exist and omits 8 that do.
- **Benefit of changing:** an index that matches `docs/adr/`; about 8 lines
  fewer.
- **Churn:** plan 68.
- **Proof:** `ls docs/adr` (0001-0008, 0015, 0017-0036 minus 0016); `git grep
  -n "ADR-00\(09\|1[0-4]\|16\)" -- . ':!docs/plan.md'`: no hits outside the plan
  (ADR numbers 0009 to 0014 and 0016 are cited nowhere).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: plan ADR table lists only the ADRs that exist`,
  docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### docs-11: `plan.md` is 2916 lines, 57 percent of it released phases

- **Rule or principle:** 5 (doc pages and size), 9.
- **Where:** [plan.md](../../plan.md): Phase 4 `476-695` (220 lines), Phase 5
  `696-954` (259), Phase 6 `983-1200` (218), Phase 7 `1201-1727` (527),
  Phase 10 `2095-2473` (379), plus the 3 KB progress paragraph at line 4.
- **What is wrong:** the file is 206805 bytes. The five released phases above
  total 1603 lines (55 percent); with Phases 0, 1, 3 and the dropped Phase 2
  (`399-475`) about 57 percent. Each carries per-commit lists, pieces for
  parallel build, spikes and risk tables that are history now (the walkthroughs,
  ADR-0035, ADR-0036 and `docs/research/phase-7-*.md` hold the same decisions).
  Line 4 repeats the phase status that `CHANGELOG.md` and tags already hold.
- **Cost of keeping:** every agent and reader loads or searches 2916 lines to
  find the open phases (9, 8, 11); `plan.md` has 68 commits of churn.
- **Benefit of changing:** the plan drops to about 1250 lines (Phases 8, 9,
  11, §0, §2 to §3, §5 to §11) and the history moves to
  `docs/research/plan-archive-released-phases.md`, byte for byte, so nothing
  is lost. Each released phase keeps a 3 to 6 line stub in §4: title, tag, commit
  range, ADRs, link to the archive.
- **Churn:** plan 68.
- **Proof:** `awk` heading offsets above; `git grep -nE "plan\.md#" -- .
  ':!docs/plan.md'`: no hits (no inbound anchors); `git grep -n "docs/plan.md"
  -- src tests`: no hits; 45 prose references use section numbers (`plan §N`),
  not line numbers, and sections §0 to §3, §5 to §11 do not move.
  CLAUDE.md says "use the exact conventional-commit titles from plan §4": the
  commit titles of released phases stay in the archive; the stubs cover them.
- **Public surface:** no.
- **Risk:** medium: CLAUDE.md calls the plan the source of truth, so moving
  text changes how agents read it; the user decides. Do it after docs-08 and
  docs-09 so dead text is deleted, not archived.
- **Proposed commit:** `docs: archive released phases of the plan`, docs-only
  (one move commit; the next review checks no line was lost with `diff`).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** docs-08, docs-09, docs-10.

### docs-12: `salvage.md` was never filled in

- **Rule or principle:** 6 (code, here docs, is a liability), 9.
- **Where:** [salvage.md:1-52](../../salvage.md#L1-L52),
  [plan.md:59-89](../../plan.md#L59-L89) (§1, 31 lines).
- **What is wrong:** `salvage.md` opens "Status: the audit has not been done
  yet", every table is empty and the three counts say "not counted yet". It
  has had one commit (`51a934e`) and is the same checklist as plan §1, in
  other words. The salvage audit was a Phase 0 step for porting old code
  ("Port items become Phase 0-2 tasks"); no old code was ported and Phase 2 is
  dropped.
- **Cost of keeping:** 52 empty lines, a duplicate of plan §1, a promise of
  work that is not coming.
- **Benefit of changing:** 1 doc page and 83 lines fewer, one open question
  less.
- **Churn:** `salvage.md` 1 commit.
- **Proof:** `git log --oneline -- docs/salvage.md`: one commit; `git grep -n
  "salvage" -- . ':!docs/plan.md' ':!docs/salvage.md'`: only
  `CHANGELOG.md:758`; no test, no source.
- **Public surface:** no.
- **Risk:** low. The user decides if the audit is still wanted; if it is,
  keep `salvage.md` and delete plan §1 (the checklist stays in one place).
- **Proposed commit:** `docs: drop salvage.md and plan section 1`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** docs-11 (same file, plan §1 is a 31-line block).

## Config and metadata

### cfg-01: `CRISOL_CONFIG` is read but documented nowhere

- **Rule or principle:** 9, 10 (it names the public surface: environment
  variables).
- **Where:** [settings.py:176-186](../../../src/crisol/config/settings.py#L176-L186),
  [crisol.example.yaml:1-4](../../../config/crisol.example.yaml#L1-L4).
- **What is wrong:** `load_settings` reads `CRISOL_CONFIG` to choose the
  settings file, before the default `~/.config/crisol/config.yaml`. The
  example file says "Any key can be overridden with `CRISOL_<KEY>`" but not
  how to point at another file. Two integration tests use it
  (`tests/integration/test_perf_flow.py:155`, `test_tune_flow.py:182`).
- **Cost of keeping:** an undocumented knob on the public surface.
- **Benefit of changing:** one sentence in `crisol.example.yaml` and the
  settings section of `runtime.md`.
- **Churn:** `crisol.example.yaml` few; `settings.py` see R-config.
- **Proof:** `git grep -n "CRISOL_CONFIG" -- . ':!docs/plan.md'`: hits
  `settings.py:176,185`, `tests/unit/config/test_settings.py:26` and the two
  integration tests; none in README, `docs/`, `config/`. The other 15
  `CRISOL_*` keys are documented by the example file's rule.
- **Public surface:** yes: environment variables. Documents it, does not change
  it.
- **Risk:** low.
- **Proposed commit:** `docs: document CRISOL_CONFIG`, docs-only (plus an
  example-file comment).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cfg-02: Roles `code` and `critic` have no consumer

- **Rule or principle:** 6; plan Phase 9 "reflection-loop leftover".
- **Where:** [domain/models.py:19-20](../../../src/crisol/domain/models.py#L19-L20)
  (`CODE`, `CRITIC`), [model.py:125](../../../src/crisol/entrypoints/cli/model.py#L125)
  (`--role` help), [models.yaml:11](../../../config/models.yaml#L11),
  [runtime.md:221](../../runtime.md#L221),
  [yaml_registry.py:5](../../../src/crisol/infrastructure/registry/yaml_registry.py#L5),
  [models-moe.yaml:35](../../examples/models-moe.yaml#L35).
- **What is wrong:** `ModelRole` has three values; `critic` is the reflection
  loop's role (ADR-0034) and `code` was for a code model. Only `CHAT` is
  consumed: `default_for(` has one caller (`chat_session.py:152`,
  `ModelRole.CHAT`) and `perf_probes.py:308` filters on `CHAT`. The other two
  values are only data a user may write in `models.yaml`.
- **Cost of keeping:** 3 doc places and many tests carry `code` and `critic`
  roles; each new role-based feature must decide what they mean.
- **Benefit of changing:** a smaller enum and one doc line fewer, or none if
  the user wants roles as free tags.
- **Churn:** `config/models.yaml` 12 commits.
- **Proof:** `git grep -nE "ModelRole\.(CODE|CRITIC)" -- src`: one hit,
  the enum definition (`models.py:19-20`); `bootstrap.py:279` builds
  `frozenset(ModelRole)` (all roles). `git grep -n "critic" -- src config
  docs/runtime.md`: the lines above only. Tests that mention them:
  `tests/contracts/model_registry_harness.py:67-105`,
  `tests/unit/application/test_model_list.py`, `test_model_edit.py`,
  `tests/unit/domain/test_models.py:59-62,160-162`, and more (cross-area:
  readers of `src/` and `tests/` own the code side).
- **Public surface:** yes: `models.yaml` `roles` values, `model add --role`,
  `--help` text of `model add`, a `models.yaml` that uses `critic` would stop
  loading. The user decides at the gate.
- **Risk:** high (public surface; owner's `models.yaml` may use them; the MoE
  example uses `code`).
- **Proposed commit:** none until the user decides; if approved, remove
  `critic` only, as a code commit and then a tests-only commit.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### cfg-03: `pyproject.toml` text still names the loop and a sandbox

- **Rule or principle:** 6.
- **Where:** [pyproject.toml:4](../../../pyproject.toml#L4) (description),
  [pyproject.toml:81](../../../pyproject.toml#L81) (slow marker text).
- **What is wrong:** `description = "Local LLM platform: chat, reflection loop,
  OpenAI-compatible surface over llama.cpp."`: no loop exists (ADR-0034) and
  no OpenAI-compatible server is built. The marker says "slow: requires
  running llama-swap/GPU or Docker sandbox": no sandbox exists.
- **Cost of keeping:** wrong package metadata (it shows on PyPI-style
  listings and in `uv` output) and a wrong `pytest --markers` line.
- **Benefit of changing:** the text matches the product.
- **Churn:** `pyproject.toml` 26.
- **Proof:** `git grep -nE "reflection loop|sandbox" -- pyproject.toml`: the
  two lines; `git grep -n "sandbox" -- src tests`: no hits.
- **Public surface:** no (package metadata is not on the method's list; a
  changelog line is still good).
- **Risk:** low.
- **Proposed commit:** `chore: package description and slow-marker text`,
  config-only; do with deps-01 to avoid two edits.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cfg-04: CI triggers on a `dev` branch that does not exist

- **Rule or principle:** 6.
- **Where:** [ci.yml:5](../../../.github/workflows/ci.yml#L5).
- **What is wrong:** `push: branches: [main, dev]`. The workflow in CLAUDE.md
  names `phase-N`, `hotfix/` and `docs/` branches, merged by pull request;
  `pull_request` already runs CI on them.
- **Cost of keeping:** one dead trigger; a reader asks where `dev` is.
- **Benefit of changing:** the trigger matches the workflow.
- **Churn:** `ci.yml` few.
- **Proof:** `git branch -a` and `git branch -r`: no `dev`;
  `git grep -nE "\bdev\b" -- CLAUDE.md docs/adr/0018-development-workflow.md`:
  no branch of that name.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `ci: drop the dev branch trigger`, config-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.
