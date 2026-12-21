# Entrypoints and bootstrap findings

Scope: `src/crisol/entrypoints/**` (the `perf*.py` CLI modules belong to
another reader; they are quoted here only where they share a helper with the
rest) and `src/crisol/bootstrap.py`. Read-only review on the head of
`phase-9` (v0.8.1). Method: [../phase-9-method.md](../phase-9-method.md).

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| bs-01 | Split `bootstrap.py` into one module per command group | 2, 5, 8, 13 | no | medium | L | refactor: split bootstrap by command group |
| ep-01 | One `say` for five identical "print one plain line" helpers | 9 | no | low | S | refactor: share the plain-line printer |
| ep-02 | One terminal gate for `stdin_is_tty`, `ask_user` and four "ask first" flows | 9, 3 | no | low | M | refactor: share the ask-first gate |
| ep-03 | One report table builder for `bench_report` and `bench_eval_report` | 9 | no | low | M | refactor: share the report table builder |
| ep-04 | Move the pull orchestration out of `cli/model.py` | 2, 7 | no | low | S | refactor: split model pull out of cli model |
| ep-05 | `bench` loads the whole eval stack on every call | 5, 13 | no | medium | M | perf: load the eval group only when used |
| ep-06 | Two sources of the version number | 9, 3 | yes (generated editor files) | medium | S | refactor: read the version from one place |
| ep-07 | The lazy command list has no test that pins it to the eager one | 4 | no | low | S | test: pin lazy command list to the real commands |
| bs-02 | `build_image_tags` is an alias of `build_compose_env` | 9, 6 | no | low | S | refactor: drop the build_image_tags alias |
| bs-03 | `settings.runtime == "llamaswap"` is repeated in nine builders | 9 | no | low | S | refactor: name the llama-swap switch once |
| bs-04 | `build_model_catalog` and `build_editor_source` are twins | 9 | no | low | S | refactor: share the registry read of both builders |
| ep-08 | Name the repeated error tuples of `cli/model.py` | CLAUDE.md readability rule | no | low | S | refactor: name the model command error tuples |

Counts by risk: high 0, medium 3 (bs-01, ep-05, ep-06), low 9. Rejected with
a reason: see the last section.

## Measures taken for this review

- `bootstrap.py`: 1,015 lines, 35 commits touching it (the most changed file),
  68 import statements (about 65 modules), 36 `build_*` functions (40 `def`s),
  fan-in 12 modules in `src` (every `entrypoints/cli` command module that
  needs a port) and 10 test files.
- Start-up (`python -X importtime`, this machine, one sitting, so a hint and
  not a `crisol perf` figure): `import crisol.bootstrap` costs about 350 ms
  cumulative, of which `crisol.config.settings` is about 106 ms and `httpx`
  about 54 ms. Importing the command module of `runtime`, `tune`, `perf`,
  `doctor` and `model` costs 370 to 400 ms each, so the command module itself
  adds about 20 to 50 ms and almost the whole cost is the bootstrap import.
  `bench` costs 466 ms (ep-05). A bare interpreter starts in 20 ms.
- `entrypoints/cli/common.py`: fan-in 28, 5 commits, 107 lines of stable
  helpers. It is a hub by count but not a problem: small, stable, no imports
  of other cli modules. Not a finding.
- `entrypoints/cli/tune_run.py`: fan-in 6 and imported by three `perf_*`
  modules for `say` and `ask_to_go_on` (the perf group depends on the tune
  group). Fixed by ep-01 and ep-02.
- Layer check: no module under `entrypoints/` imports `infrastructure`
  (grep for `crisol.infrastructure` under `src/crisol/entrypoints` gives no
  hits), and `bootstrap.py` imports no entrypoint. No boundary break found.
  The only back door is `perf.py:77`, a function-local
  `from crisol.entrypoints.cli.main import app`, which is a sibling inside the
  same layer and is deliberate (it runs the command in process).
- Files touched by a typical change, today (counted from the code, not from
  history): a new CLI option on `model add`/`set` is `model.py` twice
  (the two signatures and the two docstrings), `application/model_edit.py`,
  tests and CHANGELOG. A new command group is the group module,
  `help_texts.py`, `lazy.py` (entry plus `LIST_ORDER`), `bootstrap.py` and
  tests. After bs-01 the `bootstrap.py` step becomes a small module of its
  own group, so the file count stays and the size of the touched file falls.

### bs-01: Split `bootstrap.py` into one module per command group

- **Rule or principle:** 2 (soft software: most changed file), 8 (internal
  dependency: every command pays for every adapter), 5 and 13 (start-up time).
  Plan section 6: `bootstrap` stays the only place that instantiates adapters.
- **Where:** [bootstrap.py:1-1015](../../../src/crisol/bootstrap.py#L1-L1015).
  Groups by line range today: constants, `Container` and the port choosers
  (148-393), model file work (395-565), UI (567-593), doctor sources
  (595-679), tune (681-908), perf (911-1015).
- **What is wrong:** one module holds the builders of every command group.
  A command that needs one port, for example `crisol runtime status`
  (`runtime.py:17`, `build_runtime_tools`), imports the tune tools, the perf
  facts, the doctor probes and the editor adapters too. The 35 commits all
  edit the same file, so two changes in flight conflict on it.
- **Cost of keeping:** about 350 ms of every command start-up is this import
  (measured above); one 1,015-line file edited by a third of the history.
- **Benefit of changing:** each command imports only the builders of its
  group; a change to the tune wiring touches a 230-line file. Proposed groups
  (names are proposals; one builder never lives in two groups):
  1. `bootstrap/ports.py`: `Container`, `build_container`, `build_provider`,
     `build_registry`, `build_fake_registry`, `build_runtime`,
     `build_hardware`, `build_model_config_source` (about 150 lines; what
     `chat`, `bench`, `doctor`, `completion` need).
  2. `bootstrap/models.py`: store, header parser, catalog, safe writer,
     editors, edit, remove and apply tools, config writer, running ids
     (about 300 lines; `model`, `connect`).
  3. `bootstrap/runtime.py`: `build_runtime_tools` (`runtime` command).
  4. `bootstrap/ui.py`: controller, readiness (about 30 lines).
  5. `bootstrap/doctor_sources.py`: probe, tags, files, env, served models,
     deep probes (about 85 lines).
  6. `bootstrap/tune.py`: tune tools and parts, run deps, scratch tools,
     reload check, expected context, `find_model`, `read_header`,
     `read_prompt`, `build_gpu_sensor` (about 230 lines).
  7. `bootstrap/perf.py`: perf parts, facts, `find_repo_root` (about 105
     lines).
  Effect on "files touched per change": unchanged in count (one builder file
  plus the command module plus tests), but the builder file is 30 to 300
  lines instead of 1,015, and a `Container` field is the only reason to
  touch `ports.py`. Churn of 35 commits spreads over about seven files.
  Effect on speed: the `runtime`, `ui`, `model` and `connect` commands stop
  importing the tune, perf and doctor application modules. The saving is
  between zero and the roughly 245 ms that bootstrap adds over settings; the
  real number comes from `crisol perf compare`.
- **Churn:** 36 file entries in `git log --name-only -- src/crisol/bootstrap.py`
  (35 commits).
- **Proof:** sameness of purpose, not duplication. Import counts from
  `python -X importtime -c "import crisol.bootstrap"` (above). Importers:
  `git grep -ln "crisol.bootstrap" -- src tests` lists 12 src modules and 10
  test files. Names the tests use through the module:
  `tests/unit/test_bootstrap*.py` call `bootstrap.build_*`, `find_model`,
  `read_header`, `read_prompt`, `find_repo_root`, `FALLBACK_CONTEXT` and
  monkeypatch `bootstrap.port_in_use` (`test_bootstrap.py:385`).
- **Plan compliance:** the plan tree (plan line 127) names `bootstrap.py` and
  says it is the only module that instantiates adapters. A package
  `crisol/bootstrap/` keeps that sentence true (all of it is `crisol.bootstrap`)
  but is a change to the plan tree, so the user decides. The import-linter
  contracts that name `crisol.bootstrap` as `source_modules` or as a
  forbidden target already cover submodules. One contract needs its text
  changed: `ignore_imports = ["crisol.bootstrap -> crisol.infrastructure.**"]`
  matches only the module itself; it must become
  `"crisol.bootstrap.** -> crisol.infrastructure.**"` (it has
  `unmatched_ignore_imports_alerting = "none"`, so a missing change would
  not warn, it would fail `make imports` at once).
- **Rule 4 note:** a refactor commit must leave the tests untouched. Keep
  `crisol/bootstrap/__init__.py` as a facade that re-exports every public
  name lazily (a module `__getattr__`), so `from crisol.bootstrap import X`
  and `bootstrap.X` in the tests still work and the lazy import benefit
  survives. One test breaks by design: `monkeypatch.setattr(bootstrap,
  "port_in_use", ...)` patches the facade, not the module that calls it.
  That is a tests-only commit before the split (patch the real module), per
  rule 4. Then the entrypoints move to the group modules in later small
  commits.
- **Public surface:** no (no command, option, text or setting changes).
- **Risk:** medium: many callers, but the facade keeps them; the one
  contract line and the one monkeypatch above are the known edges.
- **Proposed commit:** `refactor: split bootstrap by command group`, code-only
  (plus `pyproject.toml` contract line); preceded by a tests-only commit
  `test: patch port_in_use where it is used`.
- **Expected effect on execution time:** `crisol perf` probes `imports`,
  `help`, `version` and the command probes for `runtime` and `ui`: down.
  Measured later.
- **Effort:** L.
- **Depends on:** the user's say on the plan tree. None otherwise.

### ep-01: One `say` for five identical "print one plain line" helpers

- **Rule or principle:** 9 (merge at the third occurrence). The five copies
  also drag a layer-internal dependency (principle 8).
- **Where:** [tune_run.py:214](../../../src/crisol/entrypoints/cli/tune_run.py#L214),
  [tune_choose.py:264](../../../src/crisol/entrypoints/cli/tune_choose.py#L264),
  [tune_report.py:219](../../../src/crisol/entrypoints/cli/tune_report.py#L219),
  [bench_eval_compare.py:205](../../../src/crisol/entrypoints/cli/bench_eval_compare.py#L205),
  [bench_eval_report.py:152](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L152).
  The same call written inline in 13 more places (`bench.py:260,277`,
  `bench_report.py:173,304`, `bench_eval.py:256,291`, `doctor.py:255`, ...).
- **What is wrong:** five functions with the same body,
  `console.print(text, markup=False, highlight=False, soft_wrap=True)`, and
  the same docstring, under the names `say`, `print_line` (three times) and
  `print_message`. The three `perf_*` modules import `say` from `tune_run`
  (`perf_run.py:23`, `perf_profile.py:36`, `perf_compare.py:23`, plus
  `perf_report.py:23`), so the perf group depends on the tune group for a
  one-liner.
- **Cost of keeping:** a change to how plain lines print (a style, a width)
  is five edits and a hunt for the inline ones; a reader meets four names
  for one idea.
- **Benefit of changing:** one function, one name, no perf-to-tune import.
  About -35 lines for the five definitions (the docstrings are 7 lines each).
- **Churn:** the five files have 2 to 6 commits each (not hot).
- **Proof:** sameness. The five bodies are line-for-line equal (compared at
  the lines above); only the parameter name `message` vs `text` differs. No
  test patches any of the five (`git grep -n "print_line\|print_message" --
  tests` shows no `setattr` on them).
- **Public surface:** no.
- **Risk:** low: pure output helper, covered by every report test. If a test
  imports one of the five names by module path, the old name stays as a
  re-import until a tests-only commit repoints it (rule 4).
- **Proposed commit:** `refactor: share the plain-line printer`, code-only; the
  new home is a small `cli/terminal.py` (also used by ep-02), not `common.py`,
  so `common.py` does not grow into a hub.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-02: One terminal gate for `stdin_is_tty`, `ask_user` and four "ask first" flows

- **Rule or principle:** 9 (third occurrence, and the copies must change
  together: the "no terminal, add --yes" rule), 3.
- **Where:** `stdin_is_tty` in
  [tune_run.py:226](../../../src/crisol/entrypoints/cli/tune_run.py#L226),
  [tune_confirm.py:129](../../../src/crisol/entrypoints/cli/tune_confirm.py#L129),
  [bench_eval.py:314](../../../src/crisol/entrypoints/cli/bench_eval.py#L314);
  `ask_user` in
  [model.py:672](../../../src/crisol/entrypoints/cli/model.py#L672) and
  [tune_confirm.py:118](../../../src/crisol/entrypoints/cli/tune_confirm.py#L118);
  the flows in
  [tune_run.py:147](../../../src/crisol/entrypoints/cli/tune_run.py#L147)
  (`ask_to_go_on`),
  [bench_eval.py:259](../../../src/crisol/entrypoints/cli/bench_eval.py#L259)
  (`confirmed`),
  [tune_confirm.py:67](../../../src/crisol/entrypoints/cli/tune_confirm.py#L67)
  and [tune_apply.py:83](../../../src/crisol/entrypoints/cli/tune_apply.py#L83)
  (`agreed`).
- **What is wrong:** four flows with one shape: `if yes: go on`; `if not
  tty: exit_with_error("... but there is no terminal; add --yes ...")`; print
  a notice; `confirm("Run it?")`; on no, print "nothing was run" and return
  False. Only the wording differs. `tune_confirm.agreed` and
  `tune_apply.agreed` also thread `AskFn`/`TerminalFn` parameters so tests can
  inject the answer; `tune_run` and `bench_eval` instead call
  `typer.confirm` directly and tests monkeypatch it.
- **Cost of keeping:** a change to the rule (for example a `--no-input`
  switch, or a default of yes) is four edits in three command groups, and
  the two injection styles make the tests differ for no reason.
- **Benefit of changing:** one `ask_first(notice, question, declined, no_tty,
  yes, ask, is_terminal)` with the wording passed in, so every message stays
  byte-identical. About -60 lines (three `stdin_is_tty`, one `ask_user`,
  three flow bodies reduced to calls).
- **Churn:** `tune_run` 2 commits, `bench_eval` and `tune_confirm` low; the
  rule itself changed in each group when added.
- **Proof:** sameness. Bodies at the lines above; differences are the three
  message strings, the prompt text (`"Run it?"` vs `"Write this preset?"`),
  and the "nothing was run"/"nothing was written" line.
  `git grep -n "typer.confirm"` gives four hits (`bench_eval.py:289`,
  `tune_run.py:165`, `model.py:680`, `tune_confirm.py:126`).
- **Rule 4 conflict (known):** tests monkeypatch the module attribute:
  `monkeypatch.setattr(tune_run, "stdin_is_tty", ...)` in
  `test_perf_run.py` (7 sites, lines 150-553) and
  `monkeypatch.setattr(eval_module, "stdin_is_tty", ...)` in
  `test_bench_eval.py:203`. After the merge the patch must reach the shared
  module, so a tests-only commit comes first that patches a seam both the
  old and the new code honor (for example the injected `is_terminal`
  parameter `tune_confirm` already has), and only then the refactor.
- **Public surface:** no, if every string is passed unchanged. Texts are part
  of `--help`-adjacent output, so the proof is a before/after capture of the
  four refusal messages.
- **Risk:** low to medium: a safety question (the GPU runs). The existing
  tests for the four flows pass untouched only if both injection styles keep
  working; the shared function must accept both a `confirm` default and an
  injected `ask`.
- **Proposed commit:** `refactor: share the ask-first gate`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** ep-01 (same `terminal.py`).

### ep-03: One report table builder for `bench_report` and `bench_eval_report`

- **Rule or principle:** 9 (the copies must change together: the folding and
  width rule of the model column), 7.
- **Where:**
  [bench_report.py:34-60](../../../src/crisol/entrypoints/cli/bench_report.py#L34-L60)
  and
  [bench_eval_report.py:43-62](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L43-L62)
  (`Column`);
  [bench_report.py:176-206](../../../src/crisol/entrypoints/cli/bench_report.py#L176-L206)
  and
  [bench_eval_report.py:164-194](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L164-L194)
  (`make_table`, with the same 8-line docstring);
  [bench_report.py:220](../../../src/crisol/entrypoints/cli/bench_report.py#L220)
  and [bench_eval_report.py:197](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L197)
  (`shown_columns`). Also `Table(box=None, pad_edge=False, padding=...)` built
  by hand in seven places
  (`perf_compare.py:128`, `perf_profile.py:256`, `perf_report.py:160`,
  `tune_choose.py:204`, `tune_report.py:127` and the two above) and
  `MISSING = "-"` defined four times (`bench_report.py:30`,
  `perf_compare.py:25`, `perf_report.py:25`, `tune_report.py:29`).
- **What is wrong:** `bench_eval_report` already imports `MISSING`,
  `longest_word`, `number` and `think_text` from `bench_report`, so the
  modules are coupled; yet `Column`, `shown_columns` and `make_table` were
  copied, and differ only in the row type (`ReportRow` vs `EvalReportRow`)
  and in how the cell texts are made (`cells(row, wide)` vs a list
  comprehension).
- **Cost of keeping:** a fix to the width rule is two edits; the
  `bench_report` version has a `cells` helper the eval one lacks, so they
  already drifted.
- **Benefit of changing:** a generic `Column[Row]` and one
  `make_table(rows, columns, wide)` in `cli/tables.py` (PEP 695 generics fit
  Python 3.12 and mypy strict). About -45 lines. The five `perf`/`tune`
  tables with a different padding use the same constructor; do those only if
  the commit stays small, otherwise leave them (2 copies of
  `padding=(0, 1, 0, 2)` is below the third-occurrence rule, but there are
  five).
- **Churn:** 1 commit each for the two report modules.
- **Proof:** sameness, both places listed above and compared line by line:
  the 30-line body of `make_table` is equal except `texts = ...` (line 190 vs
  178). `git grep -n "Table(box=None"` gives 7 hits.
- **Public surface:** no (table output stays identical; the proof is a
  `CliRunner` capture of both reports before and after).
- **Risk:** low: rendered output is covered by `test_bench_report.py` and
  `test_bench_eval_report.py`.
- **Proposed commit:** `refactor: share the report table builder`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### ep-04: Move the pull orchestration out of `cli/model.py`

- **Rule or principle:** 2 (second most changed CLI file: 14 commits),
  7 (680 lines, the largest CLI module, one first screen cannot explain it).
  Same convention as `tune_*.py` and `perf_*.py`: one module per command.
- **Where:** [model.py:228-420](../../../src/crisol/entrypoints/cli/model.py#L228-L420)
  (`pull_command`, `run_pull`, `skips_check`, `available_bytes`, `make_plan`,
  `stop_if_refused`, `show_progress`: about 190 lines of the 680).
- **What is wrong:** one module holds seven commands. The pull command alone
  carries the fit-check policy (`skips_check`, the `--force` fallback on an
  unreadable header in `make_plan`) and the progress drawing. That policy
  is not CLI wording, but moving it to `application/model_pull.py` needs a
  design (an outcome type, no `typer.echo` there), which is more than a
  consolidation. The cheap, two-way step is to split the file by command
  without changing behavior.
- **Cost of keeping:** every one of the 14 commits on `model.py` reads and
  rebuilds a 680-line module; the imports block alone is 60 lines
  (`model.py:19-76`) because every command's application imports sit in it.
- **Benefit of changing:** `model.py` falls to about 480 lines and a pull
  change stops touching the file `add`/`set`/`remove`/`apply` live in;
  imports per module drop. Lines removed: none (it is a move).
- **Churn:** 14 commits (`git log --name-only -- model.py`; tied with
  `main.py` and `connect.py` at the top of the CLI).
- **Proof:** `git grep -n "run_pull\|skips_check\|available_bytes\|make_plan\|stop_if_refused\|show_progress" -- src tests`:
  the helpers are called only inside the pull path; the tests are in
  `tests/unit/entrypoints/cli/test_model_pull.py` (a separate test file
  already exists, which shows the seam).
- **Public surface:** no (`crisol model pull` unchanged).
- **Risk:** low; tests import the helpers by `crisol.entrypoints.cli.model`
  path, so `model.py` keeps a re-import until a tests-only commit repoints
  them.
- **Proposed commit:** `refactor: split model pull out of cli model`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none. ep-08 is easier after it.

### ep-05: `bench` loads the whole eval stack on every call

- **Rule or principle:** 5 and 13 (start-up time); principle 8 (imports per
  module).
- **Where:** [bench.py:32](../../../src/crisol/entrypoints/cli/bench.py#L32)
  (`from crisol.entrypoints.cli.bench_eval import EVAL_HELP, eval_app`) and
  [bench.py:52](../../../src/crisol/entrypoints/cli/bench.py#L52)
  (`bench_app.add_typer(eval_app, ...)`).
- **What is wrong:** `lazy.py` loads `bench` only when `crisol bench ...` is
  run, but `bench.py` then imports `bench_eval`, `bench_eval_report` and
  `bench_eval_compare` (about 970 lines and their application modules)
  although `crisol bench --model x` never uses them.
- **Cost of keeping:** `import crisol.entrypoints.cli.bench` takes 466 ms
  against 370 to 400 ms for every other command module (this machine, one
  sitting): about 70 to 95 ms more on every `crisol bench` run.
- **Benefit of changing:** the same lazy idea as `lazy.py` for the nested
  group. A subcommand group `eval` registered through a stub that loads
  `bench_eval` on demand. The `--help` tree must stay equal.
- **Churn:** `bench.py` 11 commits, `bench_eval.py` few.
- **Proof:** `python -X importtime -c "import crisol.entrypoints.cli.bench"`
  gives 465,641 us cumulative; `...cli.bench_eval` alone 369,499 us;
  `...cli.runtime` 371,206 us; `...cli.model` 392,991 us. The difference is
  not noise-proof (one run each); `crisol perf compare` must confirm
  before the commit is kept.
- **Public surface:** no, provided `crisol bench --help` and
  `crisol bench eval --help` text and the completion stay byte-equal; compare
  both before and after.
- **Risk:** medium: it extends `lazy.py` (the invariant "the help list equals
  the eager one" has no test, see ep-07, which must come first).
- **Proposed commit:** `perf: load the eval group only when used`, code-only.
- **Expected effect on execution time:** the `crisol bench --help` and
  `crisol bench` start-up probe: down by the figure above, to be measured.
- **Effort:** M.
- **Depends on:** ep-07.

### ep-06: Two sources of the version number

- **Rule or principle:** 9 (two copies that must agree), 3.
- **Where:** [connect.py:256-266](../../../src/crisol/entrypoints/cli/connect.py#L256-L266)
  (`package_version` reads `importlib.metadata.version("crisol-ai")`, falling
  back to `"0.0.0"`) and [main.py:36](../../../src/crisol/entrypoints/cli/main.py#L36)
  (`crisol.__version__`, "0.8.1" in
  [crisol/__init__.py](../../../src/crisol/__init__.py)).
- **What is wrong:** `crisol version` prints one source, and the editor config
  generated by `crisol connect` (`editor.render(entries, base_url,
  package_version())`) stamps the other. In an editable install whose
  metadata is older than the source, the two disagree; with no metadata
  `connect` stamps `0.0.0`.
- **Cost of keeping:** a latent mismatch in generated user files.
- **Benefit of changing:** one source (`crisol.__version__`), -10 lines and
  the `importlib.metadata` import.
- **Churn:** `connect.py` 14 commits.
- **Proof:** `git grep -n "importlib.metadata" -- src` gives only
  `connect.py:15,264,265`; `git grep -n "package_version\|PACKAGE_NAME\|UNKNOWN_VERSION"`
  lists the tests that pin the fallback behavior (to be read before the
  change; they would be edited by a tests-only commit, so rule 4 order:
  tests first only if they assert the `0.0.0` fallback).
- **Public surface:** yes: the text written into the editor config files
  (a version in a header or comment) can change in the edge case where the
  two sources disagree, and the `0.0.0` fallback disappears. User decides.
- **Risk:** medium: output file format, small blast radius.
- **Proposed commit:** `refactor: read the version from one place`; code-only
  if no test asserts the fallback, else tests-only first.
- **Expected effect on execution time:** `importlib.metadata` import is
  skipped on `connect`; small, measured later.
- **Effort:** S.
- **Depends on:** the user's say (public surface).

### ep-07: The lazy command list has no test that pins it to the eager one

- **Rule or principle:** 4 (characterization test before a refactor).
- **Where:** [lazy.py:46-77](../../../src/crisol/entrypoints/cli/lazy.py#L46-L77)
  (`LAZY_ENTRIES`, `LIST_ORDER`) and
  [help_texts.py](../../../src/crisol/entrypoints/cli/help_texts.py).
- **What is wrong:** the class docstring states the invariant "the command
  list and its help texts equal those of an eager registration", but
  `git grep -ln "lazy\|LAZY_ENTRIES\|LazyGroup" -- tests` has no hits and
  `test_main.py` only checks that `version`, `runtime` and the completion
  options appear in `--help`. A command added to `lazy.py` without a
  matching `LIST_ORDER` entry would raise a `KeyError` at import; one with a
  help text that differs from the group's own `help=` would pass every test.
- **Cost of keeping:** the v0.8.1 start-up work (the most recent change in
  this area) is unguarded, and ep-05 builds on it.
- **Benefit of changing:** three small tests: every `LAZY_ENTRIES` name is in
  `LIST_ORDER`; the stub help equals the loaded group's help; the command
  list of `crisol --help` equals the list of the eager groups. No `src/`
  change.
- **Churn:** `lazy.py` and `help_texts.py` are one commit old.
- **Proof:** absence: `git grep -n "LAZY_ENTRIES\|LIST_ORDER\|LazyGroup\|help_texts" -- tests`
  has no hit; the only `--help` tests are in `test_main.py` (lines 70-134).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: pin lazy command list to the real commands`,
  tests-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (it comes first).

### bs-02: `build_image_tags` is an alias of `build_compose_env`

- **Rule or principle:** 9, 6 (code nothing needs).
- **Where:** [bootstrap.py:608-617](../../../src/crisol/bootstrap.py#L608-L617)
  and [bootstrap.py:221-223](../../../src/crisol/bootstrap.py#L221-L223); fields
  `image_tags` and `compose_env` of `Container`
  ([bootstrap.py:172-179](../../../src/crisol/bootstrap.py#L172-L179),
  [197](../../../src/crisol/bootstrap.py#L197),
  [199](../../../src/crisol/bootstrap.py#L199)).
- **What is wrong:** `build_image_tags` returns `build_compose_env(settings)`
  and the two `Container` fields therefore hold the same reader.
  `doctor.py:183,189` reads one for the models folder check and the other for
  the image pin check. The test
  `test_image_tags_and_folder_check_read_the_same_env`
  (`tests/unit/test_bootstrap.py:487`) asserts that they are equal, which
  states the redundancy.
- **Cost of keeping:** an 11-line function and a second field that every
  `Container(...)` in the tests (9 call sites) may set.
- **Benefit of changing:** delete the function (about -11 lines) and keep the
  field. Merging the two fields is the better end state but changes 9
  `Container(...)` builds and `test_doctor.py` (`image_tags=`), so by rule 4
  it is a tests-first change; this finding stops at the alias.
- **Churn:** bootstrap 35 commits.
- **Proof:** `git grep -n "image_tags\|compose_env\|build_image_tags"` over
  src, tests, docs: the hits are `bootstrap.py`, `doctor.py:183,189`,
  `test_doctor.py` and `test_bootstrap.py` and three walkthrough pages; no
  config, no `CRISOL_*` text.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: drop the build_image_tags alias`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** bs-01 is easier after it; not required.

### bs-03: `settings.runtime == "llamaswap"` is repeated in nine builders

- **Rule or principle:** 9, 7.
- **Where:** [bootstrap.py](../../../src/crisol/bootstrap.py), lines 288, 321,
  333, 600, 625, 640, 655, 667 and the `!=` forms at 776 and 804
  (`git grep -n 'runtime [!=]= "llamaswap"' -- src/crisol/bootstrap.py`);
  also `settings.hardware == "nvidia-smi"` twice (301, 718).
- **What is wrong:** each optional doctor source builds the same branch
  (`if llamaswap: wire it, else None (not wired)`), six times in a row
  (`build_ui_probe` to `build_deep_probes`).
- **Cost of keeping:** a new real runtime is a nine-site edit; a typo in the
  string passes (it is a `Literal` for mypy, but the string is written
  nine times).
- **Benefit of changing:** a constant `LLAMASWAP = "llamaswap"` and a
  `uses_llamaswap(settings)` helper, or one block in `build_container` that
  fills the six optional fields when the runtime is real. About -10 lines
  and one place to change.
- **Churn:** bootstrap 35 commits.
- **Proof:** the grep above (10 hits); the builders are 595-679, each 10 to
  14 lines, five of which are only the branch.
- **Public surface:** no.
- **Risk:** low: `test_bootstrap.py` builds the container for both
  runtimes.
- **Proposed commit:** `refactor: name the llama-swap switch once`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (do it before or after bs-01, in the same file group).

### bs-04: `build_model_catalog` and `build_editor_source` are twins

- **Rule or principle:** 9 (two copies that must always change together).
- **Where:** [bootstrap.py:377-392](../../../src/crisol/bootstrap.py#L377-L392)
  and [bootstrap.py:420-435](../../../src/crisol/bootstrap.py#L420-L435).
- **What is wrong:** both read `YamlModelRegistry(settings.models_file)` when
  `registry == "yaml"`, take its `shared` block, and otherwise use
  `build_fake_registry(settings)` with `SharedSettings()`. They differ in the
  first field (`registry.list()` against the registry itself) and the
  docstring.
- **Cost of keeping:** the "yaml or fake" decision lives in three places
  (with `build_registry`); a new registry kind is three edits.
- **Benefit of changing:** one `load_registry(settings) -> tuple[ModelRegistry,
  SharedSettings]` the two builders call. About -8 lines.
- **Churn:** bootstrap 35 commits.
- **Proof:** the two bodies above, side by side; the third site is
  `build_registry` at [bootstrap.py:243-257](../../../src/crisol/bootstrap.py#L243-L257).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: share the registry read of both builders`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-08: Name the repeated error tuples of `cli/model.py`

- **Rule or principle:** CLAUDE.md readability (name any literal collection
  used in a comparison); principle 9.
- **Where:** [model.py:173](../../../src/crisol/entrypoints/cli/model.py#L173),
  [573](../../../src/crisol/entrypoints/cli/model.py#L573),
  [667](../../../src/crisol/entrypoints/cli/model.py#L667): the same
  `except (ModelEditError, ValueError, ConfigError, OSError)`; the other
  three handlers (`model.py:214,278,632-638`) are variants that add
  `BenchCsvError`, `PullError` or `ModelStoreError`.
- **What is wrong:** a seven-command module lists which errors end a command
  seven times in four spellings; a new error type is added to some and
  forgotten in others.
- **Cost of keeping:** a forgotten error is a traceback instead of
  `error: ...` and exit 1.
- **Benefit of changing:** named tuples (`EDIT_ERRORS`, `PULL_ERRORS`)
  beside the helper that raises them. No line count change.
- **Churn:** 14 commits.
- **Proof:** `git grep -n "except (" -- src/crisol/entrypoints/cli/model.py`:
  6 hits, 3 identical.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: name the model command error tuples`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** ep-04 (apply it to the module after the split).

## Rejected with a reason (principle 1 and 12)

- **Merge `AliasOption` ... `TtlOption` and the two 10-parameter signatures of
  `model add` and `model set`** ([model.py:79-129](../../../src/crisol/entrypoints/cli/model.py#L79-L129),
  [434-535](../../../src/crisol/entrypoints/cli/model.py#L434-L535)). The
  option aliases are already shared. Typer needs each signature spelled out
  and the docstrings differ (`add` vs `set`); merging them means a typer
  dataclass trick that costs more to read than the 9 repeated lines cost to
  keep. Two copies, below the third-occurrence rule.
- **Derive `LIST_ORDER` from `LAZY_ENTRIES`.** It saves one line per new
  command; commands were added nine times in the whole history. Cost: a rule
  the reader must learn. Reject.
- **Unify `bench.show` ("n/a") and `bench_report.number` ("-").** The two
  render different text for the same case, which is the public output of
  `crisol bench`; unifying changes it.
- **Merge `continue_command` and `copilot_command`**
  ([connect.py:143-220](../../../src/crisol/entrypoints/cli/connect.py#L143-L220)).
  Two copies that differ in the instructions on standard error, the editor
  option and the labels; the option help text (70 lines of constants at the
  top) is public surface and has to stay as written.
- **Unify the three "unknown model" messages** (`model.py:212,274`,
  `connect.py:291`): two wordings, both public text; the two in `model.py`
  are already the same string and are covered by ep-08's split of the
  module.
- **Make `common.py` smaller.** Fan-in 28 with five commits: stable and
  cheap; it is not a hub that hurts.
- **`doctor.py` check assembly** (`build_server_checks`, `build_editor_checks`,
  `doctor.py:141-212`): reads as one list per group, 13 commits mostly adding
  one check each. It could move to `application/doctor`, but that is a move
  of 70 lines for no reduction in files per change (a new check still touches
  the check module, this list and the tests).

## Unused-code proof, as required by the method

No removal candidate was found in scope beyond bs-02. Checks run:
`git grep -n` for every public function name of `bootstrap.py` (all 36
`build_*` and helper names appear in `src` or `tests`; `build_header_parser`,
`build_safe_writer`, `build_ui_readiness`, `build_runtime_tools`,
`build_gpu_sensor` and `build_running_ids` have one caller each), and for every
CLI option name as text (`--wide`, `--yes`, `--force`, `--dry-run`, `--vram`,
`--presets`, `--editor`, `--path`, `--write`, `--all`): each is used by a
command and documented. `make review-hints` was not run (it needs network the
first time and writes nothing under `src/`; the counts above come from `git
grep`, `wc` and `python -X importtime`).
