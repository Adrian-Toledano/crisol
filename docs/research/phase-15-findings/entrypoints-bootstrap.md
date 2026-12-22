# Entrypoints and bootstrap findings

Scope: `src/crisol/entrypoints/**` and `src/crisol/bootstrap/**`. Read-only
review of `main` at `d91930f` (v0.12.0), centred on what grew since v0.9.0
(`model route`, `bench eval` and its split files, `perf*`, `tune_*`, `ui`,
`chat --model auto`, the lazy command list, the CPU backend wiring). Tests are
read as evidence only. Method: [../phase-9-method.md](../phase-9-method.md).
Churn is the count of commits per file from `git log --oneline --follow`; the
history is short, so the figures are small.

Several Phase 9 findings (`ep-01`, `ep-02`, `ep-03`, `ep-04`, `ep-06`, `ep-07`,
`ep-08`, `bs-01`, `bs-02`, `bs-03`) are still true on this head or have grown;
the matching ids below say so. The Phase 9 `bootstrap.py` split (`bs-01`) is
done: `bootstrap/` is now a package.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| ep-01 | Eight copies of "print one plain line" and one cross-group import of `say` | 9, 8 | no | low | S | refactor: share the plain-line printer (code-only) |
| ep-02 | `stdin_is_tty` x4, `ask_user` x2, `fail` x2 | 9 | no | low | S | refactor: share the terminal gate and the fail helper (code-only) |
| ep-03 | "no `routing:` block" check written three times | 9, 3 | no | low | S | refactor: one reader of the routing policy for the CLI (code-only) |
| ep-04 | `bench_eval.py` (873 lines) holds the item loader that `model route` imports | 2, 7, 8 | no | low | M | refactor: move eval item loading out of the bench eval command (code-only) |
| ep-05 | `model.py` (771 lines) mixes seven commands with the pull orchestration | 2, 7 | no | low | M | refactor: split model pull out of cli model (code-only) |
| ep-06 | `print_route` takes `flags: tuple[bool, bool]`; `run_one_entry` is a thin wrapper that repeats the `auto` test | 7 | no | low | S | refactor: name the route mode and fold run_one_entry (code-only) |
| ep-07 | The CPU start hint is chosen twice in `doctor.py`; `backend == "cpu"` is spelled four times in this area | 9 | no | low | S | refactor: choose the start hint once (code-only) |
| ep-08 | `make_table` of the bench and eval reports are the same 30 lines | 9 | no | low | M | refactor: share the report table builder (code-only) |
| ep-09 | The `bootstrap` facade lists every name twice and no `src` module uses it | 5, 6, 8 | no | low | M | refactor: drop the bootstrap facade, tests import the group modules (two commits, code then tests) |
| ep-10 | `build_image_tags` is an alias; `settings.runtime == "llamaswap"` is repeated nine times | 9, 6 | no | low | S | refactor: drop the build_image_tags alias (code-only) |
| ep-11 | Four error tuples repeated in `model.py` | CLAUDE.md readability | no | low | S | refactor: name the model command error tuples (code-only) |
| ep-12 | Two sources of the version number, nothing pins them | 9, 3 | no | low | S | test: pin pyproject version to `__version__` (tests-only) |
| ep-13 | No test pins the lazy command list to the registered commands | 4 | no | low | S | test: pin the lazy command list (tests-only) |

Counts by risk: high 0, medium 0, low 13. Rejected, with the reason: see the
last section.

### ep-01: Eight copies of "print one plain line" and one cross-group import of `say`

- **Rule or principle:** 9 (do not repeat code); 8 (a helper that other groups import from a command module).
- **Where:** [tune_run.py:217-226](../../../src/crisol/entrypoints/cli/tune_run.py#L217-L226), [tune_choose.py:264-273](../../../src/crisol/entrypoints/cli/tune_choose.py#L264-L273), [tune_report.py:219-228](../../../src/crisol/entrypoints/cli/tune_report.py#L219-L228), [bench_eval_compare.py:229-238](../../../src/crisol/entrypoints/cli/bench_eval_compare.py#L229-L238), [bench_eval_report.py:154-163](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L154-L163), [bench_report.py:164-174](../../../src/crisol/entrypoints/cli/bench_report.py#L164-L174), [bench.py:278](../../../src/crisol/entrypoints/cli/bench.py#L278), [bench_eval.py:372](../../../src/crisol/entrypoints/cli/bench_eval.py#L372), [doctor.py:275](../../../src/crisol/entrypoints/cli/doctor.py#L275).
- **What is wrong:** every module owns its printer: `say`, `print_line` (three times), `print_message`, `print_empty`, or an inline `console.print(x, markup=False, highlight=False, soft_wrap=True)`. The body is the same line each time. Meanwhile `perf_compare.py:23`, `perf_profile.py:36`, `perf_report.py:23`, `perf_run.py:29` and `tune_noise.py` import `say` from `tune_run`, a command module, so the perf group depends on the tune group for a printer.
- **Cost of keeping:** a change of output policy (for example an `--plain` mode) touches nine places; a new command copies the tenth.
- **Benefit of changing:** one `say` in `common.py` (about -45 lines); the perf modules stop importing `tune_run`.
- **Churn:** `tune_run.py` 2, `bench_eval_report.py` 3, `common.py` 6.
- **Proof:** sameness. `git grep -n "markup=False, highlight=False, soft_wrap=True" src/crisol/entrypoints` lists 11 lines; `git grep -n "def print_line\|def say\|def print_message\|def print_empty"` lists six definitions. Bodies at tune_run.py:226, tune_choose.py:273, tune_report.py:228 and bench_eval_compare.py:238 are byte-equal; they differ only in the parameter name (`text`) and the docstring. `bench_report.print_empty` and `bench_eval_report.print_message` differ in that the first builds its message inside.
- **Public surface:** no.
- **Risk:** low: private helpers, each covered by the command tests.
- **Proposed commit:** `refactor: share the plain-line printer` (code-only if each module keeps the name by importing it: `tests/unit/entrypoints/cli/test_tune_texts.py:72-73` reads `tune_choose.print_line` and `tune_report.print_line` as module attributes, so a re-import keeps the tests untouched).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-02: `stdin_is_tty` x4, `ask_user` x2, `fail` x2

- **Rule or principle:** 9; the copies must always change together.
- **Where:** `stdin_is_tty`: [bench_eval.py:626](../../../src/crisol/entrypoints/cli/bench_eval.py#L626), [runtime.py:138](../../../src/crisol/entrypoints/cli/runtime.py#L138), [tune_confirm.py:129](../../../src/crisol/entrypoints/cli/tune_confirm.py#L129), [tune_run.py:229](../../../src/crisol/entrypoints/cli/tune_run.py#L229). `ask_user`: [model.py:763](../../../src/crisol/entrypoints/cli/model.py#L763), [tune_confirm.py:118](../../../src/crisol/entrypoints/cli/tune_confirm.py#L118). `fail`: [bench_models.py:152-165](../../../src/crisol/entrypoints/cli/bench_models.py#L152-L165), [chat.py:382-395](../../../src/crisol/entrypoints/cli/chat.py#L382-L395).
- **What is wrong:** `return sys.stdin.isatty()` is defined four times, `typer.confirm(question, default=False)` twice, and the "Hint: run `crisol doctor` to check the server." wrapper twice, line for line.
- **Cost of keeping:** the doctor hint wording is a public output: a fix must hit both `fail`s. The tests patch each copy by module (`tune_run`, `runtime_module`, `eval_module`, 17 call sites), which is the reason they stayed separate.
- **Benefit of changing:** one terminal gate and one `fail` in `common.py` (about -40 lines). The tests keep patching `module.stdin_is_tty` because each module would import the name, so they pass untouched.
- **Churn:** `runtime.py` 5, `chat.py` 14, `bench_models.py` 1.
- **Proof:** sameness. Side by side, `bench_models.fail` and `chat.fail` differ in nothing but the file. `git grep -n "stdin_is_tty\|isatty" src` lists exactly the four definitions plus callers. Test patches: `git grep -n 'setattr(.*"stdin_is_tty"' tests` (17 hits).
- **Public surface:** no (messages stay byte-equal).
- **Risk:** low.
- **Proposed commit:** `refactor: share the terminal gate and the fail helper` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** ep-01 (same `common.py` edit; run one after the other).

### ep-03: "no `routing:` block" check written three times

- **Rule or principle:** 9 (third occurrence); 3 (the wording of a CLI flag sits in each caller).
- **Where:** [model_route.py:88-93](../../../src/crisol/entrypoints/cli/model_route.py#L88-L93), [bench_eval.py:521-526](../../../src/crisol/entrypoints/cli/bench_eval.py#L521-L526), [chat.py:213-218](../../../src/crisol/entrypoints/cli/chat.py#L213-L218).
- **What is wrong:** each calls `build_route_policy(settings)` and, on `None`, builds its own message: `no routing: block in {models_file}, nothing to route`, `... \`-m auto\` has nothing to route with`, `--model auto needs a routing: block in {models_file}`. Two raise `exit_with_error`, one raises `ConfigError`.
- **Cost of keeping:** a fourth consumer of the routing block (a likely one, ADR-0038) writes a fourth copy; the three already differ in how they fail.
- **Benefit of changing:** one `require_route_policy(settings, who)` in `common.py` that raises `ConfigError`; the callers already catch it.
- **Churn:** `chat.py` 14, `bench_eval.py` 6, `model_route.py` 2.
- **Proof:** sameness. `git grep -n "build_route_policy" src/crisol/entrypoints` shows exactly these three call sites, each followed by `if policy is None`. They differ in the message and in raising versus exiting.
- **Public surface:** no (message text kept per caller through the `who` argument).
- **Risk:** low.
- **Proposed commit:** `refactor: one reader of the routing policy for the CLI` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-04: `bench_eval.py` (873 lines) holds the item loader that `model route` imports

- **Rule or principle:** 2, 7 (first screen explains the module), 8 (fan-out).
- **Where:** [bench_eval.py:692-790](../../../src/crisol/entrypoints/cli/bench_eval.py#L692-L790) (`load_items`, `read_suites`, `pick_items`, `suite_totals`, `read_suite`), lazy import in [model_route.py:170](../../../src/crisol/entrypoints/cli/model_route.py#L170), and the `auto` helpers at [bench_eval.py:507-570](../../../src/crisol/entrypoints/cli/bench_eval.py#L507-L570).
- **What is wrong:** the module is the largest in the area and holds the options, the 157-line `eval_command` (11 options), the run loop, the confirmation, progress printing and the item reading. It imports 40 modules. `model route --eval` reaches into it with a function-level import (`from crisol.entrypoints.cli.bench_eval import load_items`), a command module used as a library, which hides a dependency edge between two commands.
- **Cost of keeping:** every eval option or suite change opens an 873-line file; `model_route` loads all of `bench_eval` (and `bench_eval_compare`, `bench_eval_report`) to read items.
- **Benefit of changing:** `eval_items.py` with the five reading functions (about 100 lines out) and `model_route` importing it at module level; `bench_eval.py` drops to about 770 lines.
- **Churn:** `bench_eval.py` 6 (new since v0.9.0, still growing with `auto` and `--against`).
- **Proof:** `git grep -n "from crisol.entrypoints.cli.bench_eval import" src` gives `bench.py:33` (command wiring) and `model_route.py:170` (`load_items`). `python3` AST count on the head: `eval_command` 157 lines, `run_eval` 53 lines. Tests: `git grep -n "load_items\|read_suites\|pick_items\|suite_totals" tests` hits only through `bench_eval` module paths; the moved names must stay importable from the old module (re-import) so the tests pass untouched.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: move eval item loading out of the bench eval command` (code-only).
- **Expected effect on execution time:** `crisol model route --eval` start-up: slightly down (fewer imports); `crisol perf` start-up probes should show it.
- **Effort:** M.
- **Depends on:** none.

### ep-05: `model.py` (771 lines) mixes seven commands with the pull orchestration

- **Rule or principle:** 2, 7. Still open from Phase 9 `ep-04`.
- **Where:** [model.py:233-512](../../../src/crisol/entrypoints/cli/model.py#L233-L512): `pull_command` (71 lines), `run_pull`, `skips_check`, `available_bytes`, `ram_bytes`, `make_plan`, `stop_if_refused`, `stop_unless_confirmed`, `show_progress`; plus `remove_command` 58 lines, `set_command` 47, `add_command` 45.
- **What is wrong:** about 280 lines (36 percent of the file) are the pull flow with the VRAM and RAM fit logic, which `--backend cpu` grew (`ram_bytes`, the `settings.backend == "cpu"` argument). The file is the most edited in the area.
- **Cost of keeping:** the hottest file of the area is also the longest; every pull change is reviewed against unrelated `add` and `remove` code.
- **Benefit of changing:** `model_pull.py` (about 300 lines) and `model.py` at about 470; `model_app` registration unchanged.
- **Churn:** 18 commits (highest in the area).
- **Proof:** the function list of the file (`grep -n "^def " model.py`); AST length scan. Callers of the moved names: `git grep -n "model import" tests/unit/entrypoints` to be re-exported or patched by the commit.
- **Public surface:** no (`crisol model --help` text and the options stay; compare before and after).
- **Risk:** low: tests exist (`test_model*.py`), but they patch names by module path, so check each patch target.
- **Proposed commit:** `refactor: split model pull out of cli model` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** ep-02 and ep-11 (same file, run first).

### ep-06: `print_route` takes `flags: tuple[bool, bool]`; `run_one_entry` is a thin wrapper that repeats the `auto` test

- **Rule or principle:** 7 (readability); CLAUDE.md "group related values", which does not fit here: the two booleans are not related.
- **Where:** [model_route.py:134-174](../../../src/crisol/entrypoints/cli/model_route.py#L134-L174) and the call at line 94 (`(show, tools)`); [bench_eval.py:412-437](../../../src/crisol/entrypoints/cli/bench_eval.py#L412-L437) and [bench_eval.py:793-826](../../../src/crisol/entrypoints/cli/bench_eval.py#L793-L826).
- **What is wrong:** `show` is meaningful only with `--eval` and `tools` only with a text (`check_form`, lines 111-114, rejects the other combinations), yet both travel as an unnamed pair and are unpacked with `show, tools = flags`. A reader of the call `print_route(settings, policy, text, (show, tools), loaded)` cannot tell which is which. `run_one_entry` (6 parameters) only adds one `console.print("reused N of M")` around `run_entry`, and tests `model_id != AUTO` while `run_entry` tests `router is not None and model_id == AUTO` two screens down.
- **Cost of keeping:** swapping the two booleans compiles and type-checks.
- **Benefit of changing:** split `print_route` into `print_decision(policy, text, tools, loaded)` and `print_split(settings, policy, show, loaded)`, chosen in `route_command`, which removes the tuple and the branch; fold the reuse line into `run_entry` or have it take `EvalOptions`.
- **Churn:** `model_route.py` 2, `bench_eval.py` 6; both are new since v0.9.0.
- **Proof:** `git grep -n "print_route\|run_one_entry" src tests` shows one caller each in `src` and none in `tests` by name (tests go through the command). `check_form` at model_route.py:98-115 makes the two flags mutually exclusive by construction.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: name the route mode and fold run_one_entry` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** ep-04 (same file for `bench_eval.py`).

### ep-07: The CPU start hint is chosen twice in `doctor.py`; `backend == "cpu"` is spelled four times in this area

- **Rule or principle:** 9; principle 3 for the string literal.
- **Where:** [doctor.py:162](../../../src/crisol/entrypoints/cli/doctor.py#L162) and [doctor.py:187-189](../../../src/crisol/entrypoints/cli/doctor.py#L187-L189); also [bootstrap/ports.py:118](../../../src/crisol/bootstrap/ports.py#L118), [bootstrap/tune.py:155](../../../src/crisol/bootstrap/tune.py#L155), [model.py:340](../../../src/crisol/entrypoints/cli/model.py#L340) and [model.py:381](../../../src/crisol/entrypoints/cli/model.py#L381).
- **What is wrong:** `CPU_START_HINT if settings.backend == "cpu" else START_HINT` is computed in `build_groups` and again in `build_server_checks`, which receives `settings` and could take the hint. The literal `"cpu"` appears 6 times in this area and 3 more in `application` (`residency_checks.py:165`, `llama_swap_config.py:51,93`, `runtime_control.py:78`).
- **Cost of keeping:** a third backend value is a nine-place edit with no compiler help.
- **Benefit of changing:** pass the hint down once; the literal itself is a `config/` and `domain` matter (a property on `Settings`), so only the hint is proposed here.
- **Churn:** `doctor.py` 17.
- **Proof:** `git grep -n 'backend [!=]= "cpu"\|backend == ' src` lists the nine hits above.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: choose the start hint once` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-08: `make_table` of the bench and eval reports are the same 30 lines

- **Rule or principle:** 9. Still open from Phase 9 `ep-03`.
- **Where:** [bench_report.py:177-230](../../../src/crisol/entrypoints/cli/bench_report.py#L177-L230), [bench_eval_report.py:166-209](../../../src/crisol/entrypoints/cli/bench_eval_report.py#L166-L209); `print_notes` at bench_report.py:282 and bench_eval_report.py:248.
- **What is wrong:** `diff` of the two bodies (type names normalised) shows one differing line: `texts = [cells(row, wide) for row in rows]` against `[[column.cell(row) for column in columns] for row in rows]`. `shown_columns`, the width rule (longest word of each header) and the column object are the same idea twice; `bench_eval_report` already imports `number` and `think_text` from `bench_report`.
- **Cost of keeping:** a width or wrapping fix in one table is silently missing in the other.
- **Benefit of changing:** one `render_table(columns, rows, wide)` (about -35 lines).
- **Churn:** `bench_report.py` 2, `bench_eval_report.py` 3.
- **Proof:** sameness, by `diff <(sed -n 177,230p bench_report.py) <(sed -n 166,209p bench_eval_report.py)` with the row type names normalised: one changed line and a helper (`longest_word`) present only in the first.
- **Public surface:** no, as long as the table text is unchanged (compare `crisol bench report` and `crisol bench eval report` output before and after).
- **Risk:** low.
- **Proposed commit:** `refactor: share the report table builder` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** ep-01.

### ep-09: The `bootstrap` facade lists every name twice and no `src` module uses it

- **Rule or principle:** 5, 6 (code no use path reaches), 8.
- **Where:** [bootstrap/__init__.py:15-95](../../../src/crisol/bootstrap/__init__.py#L15-L95) (`TYPE_CHECKING` import list), [bootstrap/__init__.py:97-155](../../../src/crisol/bootstrap/__init__.py#L97-L155) (`HOME_OF_NAME`, `__getattr__`), [tests/unit/test_bootstrap_facade.py](../../../tests/unit/test_bootstrap_facade.py) (165 lines).
- **What is wrong:** 155 lines list each of about 52 names twice (once for the type checker, once in `HOME_OF_NAME`), and a 165-line test keeps the two in step. Every `src` module imports the group module directly (`from crisol.bootstrap.models import build_route_policy`).
- **Cost of keeping:** adding a builder is three edits (the module, the `TYPE_CHECKING` list, `HOME_OF_NAME`), and the facade test fails if one is missed. No `src` module benefits.
- **Benefit of changing:** about -220 lines (155 + the 165-line test, minus the edits to 16 test imports) and one fewer place to update.
- **Churn:** `__init__.py` 4.
- **Proof:** `git grep -nE "from crisol\.bootstrap import|from crisol import bootstrap" src` returns no hits. The same grep on `tests` matches 16 files (for example `from crisol.bootstrap import Container`, `build_editors`), so tests are the only users. `python -c "import crisol.bootstrap"` loads none of the groups by design, which only matters if something imports the package; nothing in `src` does. The module docstring sentence "this package loads none of them until a name is asked for" goes with it.
- **Public surface:** no.
- **Risk:** low: two steps, first the tests import the group modules (tests-only), then the facade is emptied (code-only).
- **Proposed commit:** (1) `test: import the bootstrap group modules directly` (tests-only); (2) `refactor: drop the bootstrap facade` (code-only). One finding, two commits, in that order.
- **Expected effect on execution time:** none (nothing in `src` imports the package).
- **Effort:** M.
- **Depends on:** none.

### ep-10: `build_image_tags` is an alias; `settings.runtime == "llamaswap"` is repeated nine times

- **Rule or principle:** 9, 6. Still open from Phase 9 `bs-02` and `bs-03`.
- **Where:** [doctor_sources.py:38-47](../../../src/crisol/bootstrap/doctor_sources.py#L38-L47) (`return build_compose_env(settings)`), the nine `runtime == "llamaswap"` tests in [doctor_sources.py:33,58,72,87,102](../../../src/crisol/bootstrap/doctor_sources.py#L33), [ports.py:103,134](../../../src/crisol/bootstrap/ports.py#L103), [tune.py:183,208](../../../src/crisol/bootstrap/tune.py#L183).
- **What is wrong:** `build_image_tags` has one line of body, the call of its twin; the two `Container` fields `image_tags` and `compose_env` hold the same reader. The runtime switch is a string literal compared in nine builders.
- **Cost of keeping:** a name and an HOME_OF_NAME entry for nothing; a new runtime is a nine-place edit.
- **Benefit of changing:** drop the alias (about -12 lines, three call sites: `container.py:21,108`, `__init__.py:24,115`); the runtime switch is proposed only if a second runtime appears (two-way door, later).
- **Churn:** `doctor_sources.py` 1.
- **Proof:** `git grep -n "build_image_tags\|image_tags" src tests` lists the alias, `container.py`, the facade and the doctor checks (`ImagePinnedCheck(container.image_tags, ...)`, `CpuImageCheck(container.image_tags)`); the tests that use `image_tags` read the container field, not the builder. `git grep -n 'runtime == "llamaswap"\|runtime != "llamaswap"' src/crisol/bootstrap` lists the nine hits.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: drop the build_image_tags alias` (code-only; keep the field `Container.image_tags`).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** ep-09 if both run (same file `__init__.py`).

### ep-11: Four error tuples repeated in `model.py`

- **Rule or principle:** CLAUDE.md readability rule (name a literal collection used in a comparison). Still open from Phase 9 `ep-08`.
- **Where:** [model.py:165](../../../src/crisol/entrypoints/cli/model.py#L165), [185](../../../src/crisol/entrypoints/cli/model.py#L185), [226](../../../src/crisol/entrypoints/cli/model.py#L226), [302](../../../src/crisol/entrypoints/cli/model.py#L302), [664](../../../src/crisol/entrypoints/cli/model.py#L664), [719-725](../../../src/crisol/entrypoints/cli/model.py#L719-L725), [758](../../../src/crisol/entrypoints/cli/model.py#L758).
- **What is wrong:** seven `except (...)` clauses with four combinations of `ModelEditError, ValueError, ConfigError, ModelStoreError, PullError, BenchCsvError, OSError`; `(ModelEditError, ValueError, ConfigError, OSError)` is written three times (lines 185, 664, 758).
- **Cost of keeping:** a new domain error needs a hunt over seven clauses; one missed clause shows a traceback.
- **Benefit of changing:** two named tuples (`EDIT_ERRORS`, `STORE_ERRORS`).
- **Churn:** 18.
- **Proof:** `grep -n -A1 "except (" src/crisol/entrypoints/cli/model.py` shows the seven clauses; the three-times tuple is identical at 185, 664, 758.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: name the model command error tuples` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (do before ep-05).

### ep-12: Two sources of the version number, nothing pins them

- **Rule or principle:** 9, 3. Still open from Phase 9 `ep-06`.
- **Where:** [pyproject.toml:3](../../../pyproject.toml#L3) (`version = "0.12.0"`) and [src/crisol/__init__.py:3](../../../src/crisol/__init__.py#L3) (`__version__ = "0.12.0"`), read by `main.py:69`, `connect.py:329` and `bootstrap/perf.py:167`.
- **What is wrong:** two literals, edited by hand at each release; no test compares them.
- **Cost of keeping:** a release with one of them forgotten prints the wrong `crisol version` and writes the wrong version into the generated editor files.
- **Benefit of changing:** the cheapest fix is a test; reading the version from package metadata (`importlib.metadata`) is a code change with a cost at start-up and is not proposed here.
- **Churn:** not measured (two lines).
- **Proof:** `git grep -n "0.12.0" -- . ':!uv.lock' ':!CHANGELOG.md' ':!docs'` shows exactly these two lines plus unrelated CSV fixtures; `git grep -n "__version__" tests` has no hit.
- **Public surface:** no (the printed text stays).
- **Risk:** low.
- **Proposed commit:** `test: pin pyproject version to __version__` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### ep-13: No test pins the lazy command list to the registered commands

- **Rule or principle:** 4 (missing characterization test), 10.
- **Where:** [lazy.py:41-64](../../../src/crisol/entrypoints/cli/lazy.py#L41-L64) (`LAZY_ENTRIES`, `LIST_ORDER`) and [help_texts.py](../../../src/crisol/entrypoints/cli/help_texts.py).
- **What is wrong:** the group invariant "the command list and its help texts equal those of an eager registration" is stated in the `LazyGroup` docstring, and nothing checks it: a new command group must be added in `LAZY_ENTRIES`, in `LIST_ORDER` and in `help_texts.py`, and a forgotten one only shows as a missing command in `--help`. `HELP` texts duplicate what each group says in `typer.Typer(help=...)`, though groups already import them from `help_texts` (for example `ui.py:27`).
- **Cost of keeping:** a three-place edit with no failing test when one is missed.
- **Benefit of changing:** one test that loads every entry, compares `entry.help` with the group's own help, and checks that `LIST_ORDER` equals the sorted names plus `version`.
- **Churn:** `lazy.py` 1.
- **Proof:** `git grep -n "LAZY_ENTRIES\|LIST_ORDER\|LazyGroup" tests` returns no hit (the only test file that mentions "lazy" is the bootstrap facade test).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `test: pin the lazy command list to the registered commands` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Rejected, with the reason

- **`:raises typer.Exit:` in docstrings.** CLAUDE.md asks for `:raises Type:` when a function can raise, and `typer.Exit` is what `exit_with_error` raises. A scan over every function that calls `exit_with_error` or raises `typer.Exit` (52 functions) found all 52 document it, so the docs are consistent. A rule against it would cost 60 docstring edits for no reader. Not a finding.
- **vulture output.** The 33 hits at 60 percent are the Typer-decorated commands (`*_command`, `*_cli`, `ui_callback`), and `show_version` (the Typer option parameter). `ProviderChoice.FAKE` and `OPENAI_COMPAT` (`common.py:25-26`) are read by Typer as the `--provider` values and by `settings.provider`; they have no `git grep` hits by name only because Typer reads the enum. `bootstrap.__getattr__` is the facade hook (see ep-09). No dead function was found in `entrypoints/` or `bootstrap/`.
- **Splitting `tune_*` and `perf_*` further.** Files are 70 to 290 lines, one command each; the only shared cost is the printer, in ep-01.
- **Application strings with CLI wording (`crisol model apply`, `--ctx-size`, `docker compose -f deploy/runtime/compose.yaml ...` in `application/doctor/*`, `agent_context.py`, `copilot_instructions.py`).** These are hint texts in `application`, outside this slice; `entrypoints/cli/ui.py:28` also spells `deploy/runtime/compose.yaml` and `application/perf/cli_probes.py:30` and `application/doctor/{server,editor}_checks.py` repeat it (four literals). Passed to the application reader as a cross-slice note, not proposed here.
- **Long Typer command functions** (`eval_command` 157 lines, `bench_command` 72, `report_command` 72): the length is the option declarations (`Annotated[..., typer.Option(help=...)]`), not logic; the nesting depth of every function in the area is at most 2. Splitting them would move the public `--help` text, which needs the user's say.
- **`EvalOptions` with 11 fields.** It already is the "group related values" object the rule asks for; the cost is the count, not the shape.
