# Domain and config findings

Reader scope: `src/crisol/domain/**` (3,843 lines, 19 modules and `__init__`) and `src/crisol/config/**` (914 lines, 4 modules). Tests are
read only as evidence. Method:
[../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md).

Ranked by value over cost. Churn is the number of commits touching the file
(`git log --name-only`). Every claim below was checked with `git grep` over
`src`, `tests`, `docs` and `config`; `make review-hints` was run (vulture
named only the three unused hook parameters of
`Settings.settings_customise_sources`, which pydantic requires; coverage
shows no missed line in `domain/` or `config/`).

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| config-01 | `ConfigError` lives in the pydantic module; application and infrastructure import it | 3, 8 | no | low | S | refactor: move ConfigError to domain errors |
| config-02 | The linter does not forbid application and infrastructure importing `config` | 3 | no | low | S | build: forbid application and infrastructure importing config |
| domain-01 | Eval suite names are spelled as string literals in 7 files over 3 layers | 2, 9 | no | medium | M | refactor: one EvalSuite enum for the suite names |
| domain-02 | `crisol.domain` facade is stale and has no production importer | 6, 5 | no (see text) | medium | S | refactor: drop the unused domain facade |
| domain-03 | Perf status and group are string tuples checked by literal in about 13 places | 9, 7 | no (CSV values kept) | medium | M | refactor: StrEnum for perf probe group and status |
| domain-04 | `Experiment.baseline` and `Factor.integer` have no production writer | 6 | no | medium | S | refactor: remove the fields only tests set (two commits) |
| domain-06 | Each tuning rejection is tested twice: loosely and by exact message | 4, 9 | no | medium | S | test: drop loose rejection tests the message tables subsume |
| config-03 | `experiment_file.py` repeats "present or default" in 8 places | 9, 7 | no | low | S | refactor: optional readers on Section |
| domain-05 | The `<base>:<preset>` separator is a literal in 4 domain places and 5 more outside | 9 | no | low | S | refactor: one separator for the model id grammar |
| domain-07 | `Design.block` and `Guard.test` accept one value and nothing reads them | 6 | yes | high | S | needs the user: remove or keep |
| config-04 | `experiment_file.py` says it holds functions only; it holds constants and a class | 7 | no | low | S | docs: fix the file-order sentence |
| domain-08 | 35 copies of the blank-text check in `__post_init__` | 9, 1 | no | low | M | refactor: a `require_text` helper (lean: close) |

Counts: 12 findings; risk low 6, medium 5, high 1.

## Findings

### config-01: `ConfigError` lives in the pydantic module; application and infrastructure import it

- **Rule or principle:** 3 (boundaries the linter cannot see) and 8
  (internal dependencies). CLAUDE.md: "Layers: domain, application,
  infrastructure/entrypoints"; the contract is named "Application depends
  only on domain".
- **Where:** [settings.py:28](../../../src/crisol/config/settings.py#L28)
  (class), [errors.py:74](../../../src/crisol/domain/errors.py#L74) (the
  twin `ModelConfigError`). Importers in application:
  `application/perf/perf_probes.py:55`,
  `application/tuning/{named_preset,plan_service,scratch_preset,tune_parts,tune_tools}.py`.
  In infrastructure: `infrastructure/registry/{fields,yaml_registry,yaml_writer}.py`.
- **What is wrong:** `ConfigError` is a plain exception defined in
  `config/settings.py`, the module that imports `pydantic`,
  `pydantic_settings` and `yaml`. Six application files and three
  infrastructure files import that module only to name the exception
  (`from crisol.config.settings import ConfigError`), so each of them
  loads the settings stack and depends on a module that is neither domain
  nor a port. The domain already holds the sibling `ModelConfigError`
  (errors.py:74) and every other error the layers share.
- **Cost of keeping:** the layer rule is false in practice (9 files
  outside `entrypoints` and `bootstrap` reach into `config`). 29 files
  import `config.settings` and 26 of them import `ConfigError` (12 import
  nothing else); this makes `config.settings` a hub (fan-in 29). A change to the settings module recompiles the mental model of
  all of them.
- **Benefit of changing:** application and infrastructure depend on
  domain only; `config.settings` fan-in falls from 29 to the files that
  really use `Settings` or `load_settings` (entrypoints, bootstrap, the
  config package). No lines are removed (about 8 lines move).
- **Churn:** `settings.py` 12 commits; `errors.py` 7.
- **Proof:** `git grep -n "from crisol.config" -- src/crisol/application src/crisol/infrastructure`
  gives 9 hits, all `import ConfigError`, no other name. `git grep -l "from crisol.config.settings import" -- src`
  gives 29 files; `git grep -l "from crisol.config.settings import.*ConfigError" -- src`
  by layer: application 6, infrastructure 3, entrypoints 13, bootstrap 1,
  config 3 (26 in all). pyproject contracts: "Domain is pure" forbids
  `crisol.config`, but "Application depends only on domain"
  (pyproject.toml:107-113) does not list it.
- **Public surface:** no. `crisol.config.ConfigError` stays importable
  (settings.py re-exports from domain; `config/__init__.py:5` keeps it in
  `__all__`); the message texts do not change.
- **Risk:** low: a class move plus import lines; tests import
  `ConfigError` from `crisol.config` and pass untouched through the
  re-export.
- **Proposed commit:** `refactor: move ConfigError to domain errors`
  (code-only). Define the class in `domain/errors.py`, import it in
  `config/settings.py`, switch the 9 application and infrastructure
  imports. Entrypoints may keep the re-export.
- **Expected effect on execution time:** none expected. A small drop in
  the import time of application modules is possible (they stop importing
  pydantic through `settings`); measure with `cli.help` if the user wants
  the number.
- **Effort:** S.
- **Depends on:** none.

### config-02: The linter does not forbid application and infrastructure importing `config`

- **Rule or principle:** 3 (boundaries are respected) and 10 (two-way
  door).
- **Where:** [pyproject.toml:107-119](../../../pyproject.toml#L107-L119)
  (the "Application depends only on domain" and "Infrastructure does not
  reach up" contracts).
- **What is wrong:** the two contracts forbid `infrastructure`,
  `entrypoints`, `bootstrap`, `httpx`, `fastapi` and not `crisol.config`.
  That is why config-01 could happen unseen.
- **Cost of keeping:** the break in config-01 returns on the next import.
- **Benefit of changing:** the rule becomes machine-checked; no runtime
  effect.
- **Churn:** pyproject.toml is not a source file; the contract block has
  not changed since Phase 1.
- **Proof:** `grep -n "crisol.config" pyproject.toml` hits only the
  "Domain is pure" list (line 104). After config-01 the only importers of
  `config` outside the package are `bootstrap.py` and `entrypoints/cli/*`
  (`git grep -l "from crisol.config" -- src` minus the nine files above).
- **Public surface:** no.
- **Risk:** low. The contract fails `make check` at once if a file was
  missed, so it cannot ship broken.
- **Proposed commit:** `build: forbid application and infrastructure
  importing config` (config-only: pyproject.toml; no `src/` or tests
  change).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** config-01.

### domain-01: Eval suite names are spelled as string literals in 7 files over 3 layers

- **Rule or principle:** 9 (do not repeat code), 2 (soft software: adding a
  suite should touch few files), CLAUDE.md "name any literal collection used
  in a loop or comparison". Every other closed set in the domain is a
  `StrEnum` (`Goal`, `Source`, `Role`, `ModelRole`, `ProbeOutcome`).
- **Where:** [evals.py:6](../../../src/crisol/domain/evals.py#L6)
  (`EVAL_SUITES` tuple),
  [evals.py:111-127](../../../src/crisol/domain/evals.py#L111-L127)
  (`suite == "ifeval"`, `"gsm8k"`, `"bfcl"` comparisons). Outside the
  domain: `application/evals/runner.py:53-55`
  (`SUITE_IFEVAL`, `SUITE_GSM8K`, `SUITE_BFCL`),
  `application/evals/{bfcl:40,gsm8k:17,ifeval:45}.py`,
  `application/evals/suites.py:35-37`,
  `entrypoints/cli/common.py:25-32` (`SuiteChoice`, "as in
  `EVAL_SUITES`").
- **What is wrong:** three names are written as literals in the domain and
  re-declared as constants or enums in 6 more places. The CLI enum
  `SuiteChoice` repeats the tuple and its docstring points back at it, so
  the copies must change together.
- **Cost of keeping:** adding a suite edits at least 7 files, and a typo
  in any literal compiles and fails at run time. `EvalItem._check_answer`
  compares by literal four times.
- **Benefit of changing:** one `EvalSuite(StrEnum)` in `domain/evals.py`;
  `EVAL_SUITES` becomes `tuple(EvalSuite)` or goes. The CLI choice enum,
  the `SUITE_*` constants and the `suites.py` keys use it. Files to add a
  suite: 7 down to about 3 (enum, suite module, table). Values stay
  strings, so the CSV and `--suite` help are unchanged.
- **Churn:** `evals.py` 1 commit (new in Phase 6); the application and
  entrypoint files are being touched by the other readers' areas.
- **Proof:** `git grep -n '"ifeval"\|"gsm8k"\|"bfcl"' -- src` outside
  `domain/evals.py`: 11 hits in 7 files (listed above). `EVAL_SUITES`
  users outside the domain: `config/experiment_file.py:18,525` only.
  Tests that pin the tuple: `test_evals.py:63`.
- **Public surface:** no. `StrEnum` members equal and print as the same
  strings; `bench eval --suite` choices and `eval.csv` values do not
  change. Compare the `--help` text and a CSV before and after.
- **Risk:** medium: three layers and many callers; mypy `--strict` finds
  every site because `suite: str` becomes `EvalSuite`. Do the domain step
  first (enum added, `str` still accepted), then the callers.
- **Proposed commit:** `refactor: one EvalSuite enum for the suite names`
  (code-only; tests pass untouched because `StrEnum` equals its string).
  The domain part is mine; application and entrypoints are for their
  readers (R2, R5 areas) to confirm.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### domain-02: `crisol.domain` facade is stale and has no production importer

- **Rule or principle:** 6 (code with no use path is a removal candidate;
  the user decides) and 5 (files and lines).
- **Where:** [domain/__init__.py:1-68](../../../src/crisol/domain/__init__.py#L1-L68)
  and [config/__init__.py:1-5](../../../src/crisol/config/__init__.py#L1-L5).
- **What is wrong:** the docstring calls the 30 names in `__all__` "a
  stability surface". No file under `src/` or `tests/` writes
  `from crisol.domain import ...`; everything imports the submodule
  (`from crisol.domain.models import ...`: 112 hits). The facade was last
  edited in Phase 4 (commit 3480bff) and misses every later entity and
  port (tuning, evals, perf, bench, editors, gguf, hardware,
  `HardwareDetector`, `GpuSensor`, `ModelRuntime`, `EditorIntegration`).
  Six test files only assert `name in crisol.domain.__all__`.
- **Cost of keeping:** 68 lines and 6 tests that guard a surface nobody
  uses; it already disagrees with its own docstring, and a reader cannot
  tell which names are "stable".
- **Benefit of changing:** about 68 lines in `src/` (config's 5 lines
  likewise), plus the facade tests; one fewer import of every domain module
  when `crisol.domain` is imported (fan-out 9 modules, fan-in 0).
- **Churn:** 7 commits, none since Phase 4.
- **Proof:** `git grep -n "from crisol.domain import" -- src tests` has no
  hits. `git grep -n "crisol.domain.__all__\|crisol.domain\.[A-Z]" -- tests`:
  `test_chat.py:497`, `test_errors.py:92`, `test_model_files.py:400`,
  `test_model_ids.py:184-185`, `test_models.py`, `test_ports.py` (4).
  `docs/plan.md:129` calls it the "public API (`__all__` = stability
  surface)". Coverage: the file is fully covered because tests import it.
- **Public surface:** no by the method's list (commands, options, settings,
  CSV, config formats), but the plan names this a public API, so the plan
  and the user decide: remove it, or complete it. This is the one finding
  where the plan and the code disagree; I stop at the proposal.
- **Risk:** medium: deleting breaks 6 tests, so two commits.
- **Proposed commit:** (1) `test: stop asserting the domain facade`
  (tests-only; each removed assertion is re-covered by the real import in
  the same file); (2) `refactor: drop the unused domain facade`
  (code-only). The same pair for `config/__init__.py` if the user agrees
  (`crisol.config.__all__` is asserted only by `test_settings.py:444`).
- **Expected effect on execution time:** none to tiny (one package import
  less when `crisol.domain` is imported; every `from crisol.domain.x`
  import still runs `__init__`, which loads 9 submodules: measure with
  `cli.help`).
- **Effort:** S.
- **Depends on:** the user's say on `plan.md:129`.

### domain-03: Perf status and group are string tuples checked by literal in about 13 places

- **Rule or principle:** 9, 7 (readability), CLAUDE.md "name any literal
  collection used in a comparison".
- **Where:** [perf.py:9-10](../../../src/crisol/domain/perf.py#L9-L10)
  (`PROBE_GROUPS`, `PROBE_STATUSES`),
  [perf.py:107](../../../src/crisol/domain/perf.py#L107) (`status: str = "ok"`).
  Literals outside: `application/perf/cli_probes.py:188,399,400,480`,
  `application/perf/stack_probes.py:340`,
  `application/perf/compare.py:145`, `application/perf/report.py:134,147`,
  `application/perf/perf_probes.py:186`, `application/perf/profile.py:362`,
  `entrypoints/cli/perf_run.py:26` (`REFUSED = "refused"`, a fourth
  copy of the value), and `PerfProbe("cli.doctor", "cli", ...)` group
  literals in `application/perf/perf_catalog.py:26-57` (about 20).
- **What is wrong:** `"ok"`, `"partial"`, `"failed"` and `"refused"` are
  compared and built as bare strings, and one is redefined as a constant in
  the CLI. A misspelled status passes the type checker.
- **Cost of keeping:** adding a status or group is a grep, not a compile
  error; the CLI already drifted into its own `REFUSED`.
- **Benefit of changing:** two `StrEnum`s in `domain/perf.py`, the same
  pattern as the other domain enums; mypy finds every site.
- **Churn:** `perf.py` 1 commit (Phase 10); the users are new code.
- **Proof:** `git grep -n '"refused"\|"partial"\|"failed"' -- src/crisol/application/perf src/crisol/entrypoints`
  hits listed above; `git grep -n 'status == "ok"' -- src` gives
  `compare.py:145`, `report.py:134,147`. `PROBE_GROUPS` outside domain: 19
  hits, `PROBE_STATUSES`: 0 outside (so the status tuple is checked only in
  the domain constructor).
- **Public surface:** no change intended: `perf.csv` has `group` and
  `status` columns, whose values must stay `cli`, `ok`, and so on. A
  `StrEnum` prints its value; check with a CSV written before and after
  (byte-equal). The `perf` command output and `--help` stay equal.
- **Risk:** medium: touches the CSV writer path that `perf compare` reads.
- **Proposed commit:** `refactor: StrEnum for perf probe group and status`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M (about 25 sites, mostly in `application/perf`, another
  reader's area).
- **Depends on:** none.

### domain-04: `Experiment.baseline` and `Factor.integer` have no production writer

- **Rule or principle:** 6 (code that no use path reaches; deferred work is
  marked, not removed).
- **Where:** [tuning.py:192](../../../src/crisol/domain/tuning.py#L192)
  (`integer`), [tuning.py:568](../../../src/crisol/domain/tuning.py#L568)
  (`baseline`), [experiment_file.py:287](../../../src/crisol/config/experiment_file.py#L287)
  (`baseline=None`). Readers: `application/tuning/decode.py:88`,
  `application/tuning/run_one.py:181`.
- **What is wrong:** the file loader never sets either. `TOP_KEYS`
  (experiment_file.py:36-47) has no `baseline`, `FACTOR_KEYS` has no
  `integer`, so in production `baseline` is always `None` and `integer`
  always `True`. The `else value` branch of `decode.py:88` and the
  `experiment.baseline or ...` branch of `run_one.py:181` run only from
  tests (`test_decode.py:76,107,193` set `integer=False`;
  `test_run_one.py:613,634,654` set `baseline=`). Plan line 1711 says the
  baseline is the model's current settings "unless the file names one",
  but the plan's file example and the loader have no such key.
- **Cost of keeping:** two fields, two branches and the tests that set them for
  paths a user cannot reach; `build_experiment` passes `baseline=None` by
  hand.
- **Benefit of changing:** about 20 lines in domain and config plus the
  application branches and tests, or the feature gets finished (the file
  names a baseline), which is new behavior and out of scope here.
- **Churn:** `tuning.py` 1 commit.
- **Proof:** `git grep -n "integer=\|baseline=" -- src` has no production
  writer for either (`choose_service.py:100` and `perf.py:190` are other
  `baseline=` parameters). Coverage is 100% for both files because tests
  set the fields. Plan and file disagree at plan.md:1711 versus the file
  keys at plan.md:1320-1346.
- **Public surface:** no (neither is a file key today); if the plan intends
  the key, adding it is a feature and needs the plan.
- **Risk:** medium: the plan is silent on which way to go; tests set both
  fields, so removal is a tests-only commit first, then code-only.
- **Proposed commit:** `test: stop setting fields the file cannot set` then
  `refactor: remove Experiment.baseline and Factor.integer`; or close the
  finding if the user wants the `baseline:` key (a plan item, not Phase 9).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** the user's choice.

### domain-06: Each tuning rejection is tested twice: loosely and by exact message

- **Rule or principle:** 9 (duplicate tests count) and 4 (a tests-only
  commit names the test that keeps each behavior; mutation survivors per
  module must not grow).
- **Where:** [test_tuning.py:105-373](../../../tests/unit/domain/test_tuning.py#L105-L373)
  (the `*_rejects_*` tests, about 150 lines),
  [test_tuning_messages.py:50-222](../../../tests/unit/domain/test_tuning_messages.py#L50-L222),
  [test_tuning_runs.py:104-258](../../../tests/unit/domain/test_tuning_runs.py#L104-L258)
  (about 75 lines),
  [test_tuning_runs_messages.py:131-169](../../../tests/unit/domain/test_tuning_runs_messages.py#L131-L169).
- **What is wrong:** the first files check that a bad value raises
  `ValueError` and that the message contains the field name
  (`match=field`). The `*_messages.py` files then pin the whole message of
  the same constructor call. Example: `test_tuning.py:105-131`
  (`{"flag": "batch-size"}` must name `flag`) and
  the `REJECTED` table in `test_tuning_messages.py` (`Factor("a", NUMERIC, 1, 2, flag="a")` must
  say exactly `"flag must start with a dash"`). The exact check implies the
  loose one.
- **Cost of keeping:** about 225 test lines that fail together when a
  message is reworded, and two places to update.
- **Benefit of changing:** up to about 225 test lines fewer in `tests/unit/domain`
  and a faster suite by a few milliseconds; the soft metric is the lines.
- **Churn:** `test_tuning.py` 1 commit, `test_tuning_runs.py` 1.
- **Proof (sameness):** both places above, side by side by file:line. What
  differs: the loose tests also cover some valid values and defaults
  (`test_valid_factors_keep_their_fields`, `test_*_defaults_follow_the_plan`);
  those stay. The commit must map every deleted case to its table row, run
  `make mutate FILES=src/crisol/domain/tuning.py,src/crisol/domain/tuning_runs.py`
  before and after, and keep survivors equal. I did not run mutate (read
  only), so the claim "the table subsumes each case" is verified for the
  sample above only and is the first step of the commit.
- **Public surface:** no.
- **Risk:** medium: a case the table lacks would lose its guard; the
  mutation run decides.
- **Proposed commit:** `test: drop loose rejection tests the message tables
  subsume` (tests-only).
- **Expected effect on execution time:** none measurable on `crisol perf`
  (the fast suite is not a probe).
- **Effort:** S.
- **Depends on:** none.

### config-03: `experiment_file.py` repeats "present or default" in 8 places

- **Rule or principle:** 9 (merge at the third occurrence), 7
  (readability).
- **Where:** [experiment_file.py:376-388](../../../src/crisol/config/experiment_file.py#L376-L388)
  (`build_numeric`, five `x if "x" in item.items else None`),
  [experiment_file.py:535-584](../../../src/crisol/config/experiment_file.py#L535-L584)
  (`read_int`, `read_float`, `read_text`), used from
  [build_design:458](../../../src/crisol/config/experiment_file.py#L458),
  [build_measurement:482](../../../src/crisol/config/experiment_file.py#L482),
  [build_guard:515](../../../src/crisol/config/experiment_file.py#L515).
- **What is wrong:** `Section` already has `text`, `integer`, `number` and
  `choice`, but each caller re-implements "if the key is there read it, else
  use the default" by hand: five ternaries in `build_numeric` and three
  free functions that take a `defaults: Any` and read it with
  `getattr(defaults, field or key)`. The defaults come from a dummy
  `Measurement(case="x")` and `Guard(suite=EVAL_SUITES[0])` built only to
  read their fields. The loop is stringly typed: a renamed domain field
  fails at run time, not in mypy.
- **Cost of keeping:** 8 copies of one rule; a new optional key needs a
  ternary or a `read_*` call plus a dummy-object default.
- **Benefit of changing:** `Section.text_or`, `integer_or`, `number_or`
  and `choice_or(key, default)` in the class; the three `read_*` functions
  and the five ternaries go. About 35 lines fewer and the dummy objects
  are replaced by `Measurement.max_tokens`-style defaults in plain sight.
- **Churn:** `experiment_file.py` 1 commit (Phase 7).
- **Proof:** the eight sites above;
  `git grep -n "read_int\|read_float\|read_text" -- src tests` hits only
  `experiment_file.py` (tests exercise them through `load_experiment`).
- **Public surface:** no. The error messages and key names are produced by
  `Section` as before; keep them byte-equal (the tests in
  `test_experiment_file.py` pin them).
- **Risk:** low: 704 lines of loader tests.
- **Proposed commit:** `refactor: optional readers on Section` (code-only).
- **Expected effect on execution time:** none (`tune plan` parses one
  file).
- **Effort:** S.
- **Depends on:** none.

### domain-05: The `<base>:<preset>` separator is a literal in 4 domain places and 5 more outside

- **Rule or principle:** 9 (the copies must change together).
- **Where:** [models.py:9](../../../src/crisol/domain/models.py#L9)
  (`PRESET_SEPARATOR = ":"`, never used in the domain),
  [models.py:248-249](../../../src/crisol/domain/models.py#L248-L249)
  (`f"{self.alias}:{preset.name}"`),
  [model_ids.py:72,96](../../../src/crisol/domain/model_ids.py#L72)
  (`partition(":")`, `f"{base}:{preset}"`). Outside:
  `application/model_names.py:34`, `application/agent_context.py:96,134`,
  `infrastructure/registry/yaml_registry.py:229`,
  `infrastructure/registry/fields.py:265`.
- **What is wrong:** the constant exists but `ModelId` (the class that
  owns the grammar) and `ModelSpec._merged` do not use it, and five other
  places rebuild or split an id by hand. Eight more files import the
  constant and call `.partition(PRESET_SEPARATOR)` themselves instead of
  `ModelId.parse` (for example `application/bench/report.py:116`,
  `application/bench/runner.py:250`, `application/evals/runner.py:232`,
  `entrypoints/cli/completion.py:43`). Note for the application reader:
  `application/editor_entries.py:35` defines a different
  `PRESET_SEPARATOR = " · "` with the same name.
- **Cost of keeping:** a second meaning of the same name; a change to the
  id grammar needs 9 edits found only by grep.
- **Benefit of changing:** the domain part (the one I own) is two files and
  about 6 lines changed; the grammar then lives in `model_ids.py`. The
  application and infrastructure parts are for their readers.
- **Churn:** `models.py` 11 commits, `model_ids.py` 1.
- **Proof:** `git grep -n 'PRESET_SEPARATOR' -- src` (21 hits outside the
  domain, 1 inside: the definition); literals:
  `git grep -n 'partition(":")\|:{' -- src` lines above.
- **Public surface:** no (the id text is unchanged).
- **Risk:** low.
- **Proposed commit:** `refactor: one separator for the model id grammar`
  (code-only). `model_ids.py` imports the constant from `models.py` (no
  cycle: `models` does not import `model_ids`) and uses it twice;
  `_merged` uses it twice.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### domain-07: `Design.block` and `Guard.test` accept one value and nothing reads them

- **Rule or principle:** 6 (code that no use path reaches; the user
  decides) and 10 (a public-surface change needs the user's say).
- **Where:** [tuning.py:16-17](../../../src/crisol/domain/tuning.py#L16-L17)
  (`BLOCK_MODES = ("replicate",)`, `GUARD_TESTS = ("sign",)`),
  [tuning.py:332,348-349](../../../src/crisol/domain/tuning.py#L332-L349),
  [tuning.py:446,460-461](../../../src/crisol/domain/tuning.py#L446-L461),
  [experiment_file.py:60,72](../../../src/crisol/config/experiment_file.py#L60).
- **What is wrong:** each option is a field, a validated tuple of one
  allowed value, a file key, and a doc line, but no code branches on it.
  The experiment file example sets both (`block: replicate`, `test: sign`).
- **Cost of keeping:** 2 fields, 2 constants, 2 loader reads, 2 error
  paths and their tests, for a choice that does not exist.
- **Benefit of changing:** about 25 lines across 2 source files and tests.
  It breaks any experiment file that sets the keys, so the benefit is small
  next to the cost: I lean to keep them as reserved keys (the plan mentions
  other designs) and say so in the file format doc.
- **Churn:** 1 commit.
- **Proof:** `git grep -n "design\.block\|guard\.test\|\.block\b" -- src`:
  no reader outside `tuning.py` (the other `.block` hits are
  `PlannedRun.block` and CLI `options.block`);
  `git grep -n "BLOCK_MODES\|GUARD_TESTS" -- src tests`: domain only, no
  test. `config/tune/ctx-kv-batch.yaml:20,32` and `docs/plan.md:1333,1345`
  use both keys.
- **Public surface:** yes: experiment file keys (`design.block`,
  `guard.test`).
- **Risk:** high (one-way door: users' files).
- **Proposed commit:** none until the user decides; if removed,
  `refactor: remove the single-valued block and test options` plus a
  changelog line, and the loader should keep accepting and ignoring the keys
  for one release.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** the user's say.

### config-04: `experiment_file.py` says it holds functions only; it holds constants and a class

- **Rule or principle:** 7 (the first screen explains the module) and
  CLAUDE.md file order (constants, classes, functions).
- **Where:** [experiment_file.py:3-6](../../../src/crisol/config/experiment_file.py#L3-L6)
  ("The module is ordered functions only") against lines 36-72 (seven key
  tuples) and 75 (`class Section`).
- **What is wrong:** the docstring is false; the file order itself is right.
- **Cost of keeping:** a reader trusts the sentence and looks for a missing
  class.
- **Benefit of changing:** the docstring matches the file, in line with the
  other modules' "The file is ordered ..." sentence. 0 lines saved.
- **Churn:** 1 commit.
- **Proof:** `grep -n "^class \|^[A-Z_]* = " src/crisol/config/experiment_file.py`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: fix the file-order sentence of experiment_file`
  (docstring only, no behavior).
- **Expected effect on execution time:** none.
- **Effort:** S (under 5 minutes; do it together with config-03).
- **Depends on:** none.

### domain-08: 35 copies of the blank-text check in `__post_init__`

- **Rule or principle:** 9 (more than 3 copies) against 1 (clean code, not
  a dogma) and 8 (a helper adds a hub).
- **Where:** `bench.py` 5, `chat.py` 2, `evals.py` 6, `model_files.py` 2,
  `models.py` 9, `perf.py` 4, `tuning.py` 6, `tuning_runs.py` 1 (count of
  `must not be blank`). Existing precedent for a loop:
  [model_files.py:43-44](../../../src/crisol/domain/model_files.py#L43),
  [tuning.py:580-582](../../../src/crisol/domain/tuning.py#L580).
- **What is wrong:** `if not self.x.strip(): raise ValueError("x must not
  be blank")` 30 times with exactly that shape, 5 more in an
  `is not None and not ...strip()` form. The numeric range checks (68 more)
  use at least three different wordings ("zero or more", "0 or greater",
  "zero or greater"), so a shared helper would have to keep each wording,
  or change the visible messages.
- **Cost of keeping:** about 70 lines, each class is explicit and easy to
  read, and no copy has drifted (all 35 share one message form).
- **Benefit of changing:** a `require_text(self, "name", "prompt")` helper
  would save about 30 lines net. It adds a module with fan-in of 8 and one
  more indirection in every constructor.
- **Churn:** the files change rarely (`bench.py` 2, `evals.py` 1, `perf.py`
  1).
- **Proof:** `grep -c "must not be blank" src/crisol/domain/*.py` (35);
  all but two are `if not self.<field>.strip():` followed by
  `raise ValueError("<field> must not be blank")`.
- **Public surface:** no (messages kept).
- **Risk:** low.
- **Proposed commit:** `refactor: a require_text helper for blank checks`
  (code-only). My recommendation is to close this: the saving is small, no
  copy drifted, and the helper would become a domain hub. Principle 1
  allows rejecting a rule that costs more than it gives.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

## Checked and closed (no finding)

- **Split `ports.py` (484 lines, 18 commits) by port.** Last three
  commits were whole-phase merges adding one port each (about one change a
  phase). A split touches 24 source files and the tests that import
  `crisol.domain.ports` (40 hits). Cost exceeds the gain.
- **Split `models.py` into spec, runtime and probe parts.** It holds
  `ModelSpec` and friends, `RunningModel`, `ServedModel`, `ConfiguredModel`
  and `ProbeResult`. Runtime types are used by 3 to 5 source files each, the
  split would move imports in 13 source and about 36 test files (tests
  must stay untouched in a refactor commit), and `models.py` is not
  growing. Closed on cost.
- **Split `tuning.py` (626) and `tuning_runs.py` (585).** One commit each,
  no churn; no evidence a split saves anything.
- **`Choice.warnings` and `ConfirmVerdict.failures` hold English
  sentences** (domain carrying presentation, principle 3). Fixing means a
  code layer plus a CLI mapping; no change pressure, closed.
- **`GpuReading` sits in `tuning_runs.py` while `ports.GpuSensor` returns
  it** (`ports.py:26`). Only tuning code uses the port; moving it to
  `hardware.py` touches 7 imports for no behavior. Closed. Note for the
  infrastructure reader: `GpuInfo` (`vram_used_mb`) and `GpuReading`
  (`mem_used_mb`) name the same quantity differently.
- **Five `Field(default=Path("~/..."), validate_default=True)` blocks in
  `Settings`.** A helper would save about 5 net lines. Closed.
- **YAML read-and-wrap block** (`try: yaml.safe_load(path.read_text...)`
  with `cannot read` and `invalid YAML`): present in
  `config/bench_cases.py:46`, `config/experiment_file.py:253`,
  `config/settings.py:221`, and in two infrastructure files
  (`registry/yaml_registry.py:244`, `llamaswap/config_reader.py:86`, which
  are identical to `bench_cases.py` apart from the exception class). Five
  copies, but a shared helper has no home that respects the layers
  (infrastructure should not import `config`, see config-02). Closed; the
  copies in `config/` are two plus a variant (see next point). For the
  infrastructure reader: `yaml_registry.py:244-250` and
  `config_reader.py:86-92` are the same 7 lines.
- **Robustness note, a behavior change and so out of scope:**
  `settings.py:221` calls `path.read_text()` with no encoding and catches
  only `yaml.YAMLError`, while the other four copies catch `OSError` and
  `UnicodeDecodeError`. A config file that is a directory or not UTF-8
  would raise a raw exception instead of `ConfigError`. For the backlog,
  not Phase 9.
- **Unused port methods and fields.** Every method of the 8 ports has a
  caller outside its implementations (`git grep` of `.read_head(`,
  `.default_for(`, `.unload_all(`, `.locate(` and so on gives 1 to 9 hits
  each). Every `Settings` key is read (`settings.<key>`, 1 to 10 hits each).
  `ModelRole.CODE` and `CRITIC` have no code use but are values of the
  `models.yaml` format and of the deferred loop (Phase 8): marked, not
  removed.
- **Public names used only inside the domain:** `is_safe_revision`
  (`model_files.py`), `ModelSpec.check_editor_fields`. Harmless; no
  finding.
- **Cycles and hubs.** No cycle among domain modules (errors to models to
  model_files; editors to models; tuning to evals; tuning_runs to tuning;
  ports to seven modules, the most). Fan-in by source files:
  `models` 45, `errors` 42, `tuning_runs` 41, `tuning` 27, `ports` 24,
  `perf` 18, `evals` 17, `chat` 15. No hub is a design flaw beyond
  `config.settings` (config-01).
- **External dependencies in scope.** `domain` is stdlib only (the linter
  confirms); `config` uses `pydantic`, `pydantic-settings` and `yaml`, each
  used (no extras); no new dependency is proposed.
- **vulture hints** (`settings_customise_sources` parameters
  `settings_cls`, `dotenv_settings`, `file_secret_settings`): pydantic
  calls the hook by keyword, so the names are required.
