# Application core findings (Phase 15)

Scope: the top-level modules of `src/crisol/application/*.py` (23 files,
4,538 lines with `doctor/`, 1,711 lines more) and `src/crisol/application/doctor/`.
The subfolders `bench`, `evals`, `tuning` and `perf` belong to other readers.
Focus: code added or grown since v0.9.0 (model router and its signals, CPU
backend and flags, licence notice in `model_pull`, doctor growth). Method:
[../phase-9-method.md](../phase-9-method.md); template in [README.md](README.md).

Tools run: `make review-hints` (coverage, repeated lines, churn) and
`uv run --isolated --frozen --with vulture vulture src/crisol/application
--min-confidence 60`. Vulture listed about 40 names in this slice (every
doctor check class, `run_apply`, `render_list`, `ChatSession.route` and
`stream`, `env_text`, ...). Each one is wired through `bootstrap` or the CLI
(`git grep` shows a caller), so none is unused code. No removal finding
survives. Function length scan (AST, 22+ body lines): only
`residency_checks.OrphanedGpuProcessCheck.run` (24), `fit_check.check_fit`
(29) and `model_edit.new_base` (23); all are flat and under the limit.
The two largest files, `model_edit` (551) and `model_remove` (541), are about
half docstrings; churn since v0.9.0 is one commit per file in this slice
(top: `model_edit` 9 in all, `model_remove` 8).

State of the Phase 9 findings for this slice: `app-core-01` (KV table),
`app-core-03` (MiB/GiB, now `crisol.domain.sizes`), `app-core-08`
(`ChatSession.reset`) and the `ModelId` split in `model_names` were done.
`app-core-02` and `app-core-06` are still open and come back below as
`app-core-p15-01` and `-04`.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| core-01 | Apply helpers and shared constants still live in `model_edit` (11 importers) | 3, 8 | no | low | S | refactor: move the apply helpers out of model_edit (code-only) |
| core-02 | Two different `APPLY_HINT` constants | 7, 9 | no | low | S | refactor: rename the doctor APPLY_HINT (code-only) |
| core-03 | Find-a-base loop and the unknown-model error written twice | 9 | no | low | S | refactor: remove uses find_base (code-only) |
| core-04 | `ValueError` to `ModelEditError` wrapper written four times | 9 | no | low | S | refactor: one layout-error wrapper (code-only) |
| core-05 | Doctor repeats the server-skipped result and the compose up hint | 9 | no | low | S | refactor: share doctor skip results and the up hint (code-only) |
| core-06 | `DefaultModelCheck` prints the CUDA start hint on the CPU backend | 3, 7 | yes (doctor hint text) | low | S | tests: characterize the CPU hint, then fix: use the backend hint |
| core-07 | `DOCKER_MISSING` and three callable aliases copied in `ui`, `runtime_recover`, `ui_checks` | 9 | no | low | S | refactor: one home for the docker message and runner aliases (code-only) |
| core-08 | Router: `known_models` and `model_order` list the same models | 9 | no | low | S | refactor: one model list for router and dry run (code-only) |
| core-09 | `choose_model` takes `has_tools` as a positional bool; docstring wraps broken | 7 | no | low | S | refactor: keyword-only has_tools, fix router docstrings (code-only) |
| core-10 | Four lines with no test: no-router route, unknown loaded id, doctor layout guards | 4, 6 | no | low | S | tests: cover the uncovered guards (tests-only) |

Known lows from the brief: the docstring wraps are confirmed (core-09);
`has_tools` keyword-only is confirmed (core-09); `matched_phrase` scans twice
is confirmed but rejected (see "Rejected" below); `run_auto` ignoring
`against_builds` is confirmed as a docs gap in the evals slice (see
"Rejected").

## Findings

### core-01: Apply helpers and shared constants still live in `model_edit`

- **Rule or principle:** 3 and 8 (hub; a module whose docstring says what it
  is not), 7.
- **Where:**
  [model_edit.py:1-13](../../../src/crisol/application/model_edit.py#L1-L13)
  (the docstring says `model apply` "does that, with the helpers
  `generate_checked`, `config_line` and `reload_hint` kept here"),
  [model_edit.py:27-30](../../../src/crisol/application/model_edit.py#L27-L30)
  (`COMPOSE_FILE_NAME`, `APPLY_HINT`),
  [model_edit.py:464-551](../../../src/crisol/application/model_edit.py#L464-L551)
  (`generate_checked`, `render_report`, `reload_hint`, `migration_note`,
  `config_line`).
- **What is wrong:** `model_edit` plans edits to `models.yaml`; the apply
  half (generate the llama-swap config, print the reload hint and the
  migration note) lives in it and is imported from there by `model_apply`.
  `COMPOSE_FILE_NAME` is a file name of the runtime stack and is imported
  from the edit module by `doctor/residency_checks.py:12`,
  `bootstrap/runtime.py:8` and `bootstrap/models.py:13`.
- **Cost of keeping:** 11 `src` files import `crisol.application.model_edit`
  (`git grep -l "crisol.application.model_edit import" src`), so the file is
  the fan-in hub of the area; a doctor check depends on the edit use case
  for a file name.
- **Benefit of changing:** `model_edit` falls by about 90 lines (551 to about
  460); the doctor and bootstrap no longer import the edit module.
- **Churn:** `model_edit.py` 9 commits in all (the most in the area).
- **Proof:** sameness of purpose, not duplication: `git grep -n
  "generate_checked\|config_line\|reload_hint\|migration_note" src` shows
  callers only in `model_apply.py:24-27,117,180-183` besides the definitions;
  `git grep -n COMPOSE_FILE_NAME src` shows the three importers above. Same
  finding as Phase 9 `app-core-02`; not done since.
- **Public surface:** no (moves private helpers; message text unchanged).
- **Risk:** low: pure move, tests import by name and need the new path only
  in the same commit if they import from `model_edit`; if so, split into a
  re-export commit first.
- **Proposed commit:** `refactor: move the apply helpers out of model_edit`
  (code-only; tests that import the moved names are a follow-up tests-only
  commit if the import path changes).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** core-02, core-04 (do those first, they touch the same
  lines).

### core-02: Two different `APPLY_HINT` constants

- **Rule or principle:** 7 (same name, different meaning), 9.
- **Where:**
  [model_edit.py:28-30](../../../src/crisol/application/model_edit.py#L28-L30)
  (`"models.yaml updated; run 'crisol model apply' to load it into
  llama-swap"`),
  [doctor/editor_checks.py:36-39](../../../src/crisol/application/doctor/editor_checks.py#L36-L39)
  (`"crisol model apply, then check that llama-swap loaded the new config
  (docker compose logs llama-swap)"`).
- **What is wrong:** one name, two texts. A reader grepping `APPLY_HINT`
  finds two constants; `model_remove.py:22` imports the first, the doctor
  keeps its own.
- **Cost of keeping:** a wrong import (auto-import picks the first hit) would
  change a user-facing message with no test failing in the doctor module.
- **Benefit of changing:** each constant says what it is (`EDIT_APPLY_HINT`,
  `DOCTOR_APPLY_HINT`); zero behavior change.
- **Churn:** `editor_checks.py` 1 commit since v0.9.0; `model_edit.py` 9.
- **Proof:** `git grep -n "APPLY_HINT" src`: `editor_checks.py:36,238`,
  `model_edit.py:28,500`, `model_remove.py:22,525`. Texts differ as quoted.
- **Public surface:** no (the texts stay byte-identical).
- **Risk:** low: rename only.
- **Proposed commit:** `refactor: rename the doctor APPLY_HINT` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### core-03: Find-a-base loop and the unknown-model error written twice

- **Rule or principle:** 9 (two copies that must change together; a third,
  `find_entry`, has the same shape).
- **Where:**
  [model_edit.py:195-207](../../../src/crisol/application/model_edit.py#L195-L207)
  (`find_base`),
  [model_remove.py:187-203](../../../src/crisol/application/model_remove.py#L187-L203)
  (`find_registered`),
  [model_catalog.py:61-76](../../../src/crisol/application/model_catalog.py#L61-L76)
  (`find_entry`); errors at
  [model_edit.py:432-444](../../../src/crisol/application/model_edit.py#L432-L444)
  and [model_remove.py:206-216](../../../src/crisol/application/model_remove.py#L206-L216).
- **What is wrong:** `find_registered` is `find_base` plus a `raise` when the
  result is None: both are `for spec in specs: if spec.runtime_id == base_id:
  return spec`. `unknown_model` exists in both modules with different words
  ("`set` changes an existing model or preset..." against "Run 'crisol model
  list' to see the ids"), both returning `ModelEditError`.
- **Cost of keeping:** a change in how an id matches (aliases, case) must be
  made in two or three places; `model_remove` already imports from
  `model_edit` (`APPLY_HINT`, `EditTools`), so there is no layering reason
  for a copy.
- **Benefit of changing:** about 14 lines fewer; one loop.
- **Churn:** both files 8 to 9 commits.
- **Proof:** sameness by file:line above; `git grep -n "spec.runtime_id ==
  " src/crisol/application` shows the loops at `model_edit.py:205`,
  `model_remove.py:201`, `model_catalog.py:74`. What differs: the error
  wording only. `find_entry` searches the expanded entries (presets too) and
  raises `ModelNotFound`, so it stays apart; counting it, the third copy
  justifies a shared helper for edit and remove only.
- **Public surface:** no. The two error texts are user-visible, so keep both
  texts (a parameter or two thin wrappers) or the change becomes yes.
- **Risk:** low.
- **Proposed commit:** `refactor: model remove uses find_base` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** core-01 (same file region).

### core-04: `ValueError` to `ModelEditError` wrapper written four times

- **Rule or principle:** 9 (copies must change together: the message prefix).
- **Where:**
  [model_edit.py:184-192](../../../src/crisol/application/model_edit.py#L184-L192),
  [model_edit.py:456-461](../../../src/crisol/application/model_edit.py#L456-L461)
  (`splice_checked`),
  [model_edit.py:477-486](../../../src/crisol/application/model_edit.py#L477-L486)
  (`generate_checked`),
  [model_remove.py:474-481](../../../src/crisol/application/model_remove.py#L474-L481)
  (`delete_checked`).
- **What is wrong:** three of the four are
  `try: return tools.X(...) except ValueError as error: raise
  ModelEditError(f"cannot edit models.yaml: {error}") from error`; the fourth
  (`generate_checked`) differs by one phrase. `model_remove.py` also has
  `write_models_checked` (line 428) with the same idea.
- **Cost of keeping:** 4 to 5 identical 5-line blocks; a change of the prefix
  or of the exception type touches all.
- **Benefit of changing:** one helper taking the call and the prefix; about
  15 lines fewer.
- **Churn:** `model_edit` 9, `model_remove` 8.
- **Proof:** sameness by file:line above. `git grep -n "except ValueError as
  error" src/crisol/application/*.py` shows 4 hits in the two files (plus two
  unrelated in `doctor/editor_checks.py`). Same as Phase 9 `app-core-06`;
  not done.
- **Public surface:** no (message text kept).
- **Risk:** low.
- **Proposed commit:** `refactor: one layout-error wrapper for model edit and remove`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** core-01 (do it after the move so the helper has one home).

### core-05: Doctor repeats the server-skipped result and the compose up hint

- **Rule or principle:** 9 (the copies must change together), 7.
- **Where:**
  [doctor/residency_checks.py:21-24](../../../src/crisol/application/doctor/residency_checks.py#L21-L24)
  (`SERVER_SKIPPED`),
  [doctor/server_checks.py:100-104](../../../src/crisol/application/doctor/server_checks.py#L100-L104)
  (the same result written inline);
  [doctor/server_checks.py:13](../../../src/crisol/application/doctor/server_checks.py#L13)
  (`START_HINT`),
  [doctor/editor_checks.py:35](../../../src/crisol/application/doctor/editor_checks.py#L35)
  (`UP_HINT`).
- **What is wrong:** `CheckResult(Status.WARN, "skipped: server not
  reachable", None)` exists as a constant in one module and inline in
  another. `START_HINT` and `UP_HINT` are the same string, `"docker compose
  -f deploy/runtime/compose.yaml up -d"`, in two modules; `ui_checks.py:24`
  has a third hint of the same kind. `check.py:44` already holds
  `FAKE_SKIPPED`, the natural home for sibling skip results.
- **Cost of keeping:** moving the compose file or rewording a skip means a
  grep per module; a mismatch between the CUDA and CPU hints (see core-06)
  is easier to make with several copies.
- **Benefit of changing:** two constants in `check.py`; about 8 lines fewer.
- **Churn:** `server_checks` 1, `residency_checks` 2, `editor_checks` 1 since
  v0.9.0.
- **Proof:** `git grep -n "skipped: server not reachable" src` shows
  `residency_checks.py:23` and `server_checks.py:103`; `git grep -n
  "START_HINT\|UP_HINT" src` shows the identical strings above. Same as
  Phase 9 `app-core-04` (partly fixed: `FAKE_SKIPPED` exists).
- **Public surface:** no (text kept).
- **Risk:** low.
- **Proposed commit:** `refactor: share doctor skip results and the up hint`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (core-06 after it).

### core-06: `DefaultModelCheck` prints the CUDA start hint on the CPU backend

- **Rule or principle:** 3 and 7 (a hint that is wrong for the backend).
- **Where:**
  [doctor/server_checks.py:131-136](../../../src/crisol/application/doctor/server_checks.py#L131-L136)
  (`_check_served` returns `START_HINT` when listing fails),
  [doctor.py:189-190](../../../src/crisol/entrypoints/cli/doctor.py#L189-L190)
  (the CLI passes `CPU_START_HINT` to `ServerReachableCheck` only).
- **What is wrong:** with `backend: cpu`, `ServerReachableCheck` is given
  `compose.cpu.yaml up -d`, but `DefaultModelCheck` has no `start_hint`
  parameter and always says `docker compose -f deploy/runtime/compose.yaml up
  -d`, the CUDA file. A CPU user whose server fails to list models is told to
  start the GPU stack.
- **Cost of keeping:** a wrong command in a FAIL hint for the CPU backend
  (ADR-0039), reached only when `available()` raises `ProviderError`.
- **Benefit of changing:** the hint is right on both backends.
- **Churn:** `server_checks.py` 1 commit since v0.9.0 (the CPU one).
- **Proof:** `git grep -n "START_HINT" src/crisol/application/doctor` shows
  line 136 using the module constant, while `ServerReachableCheck.__init__`
  (line 35) takes `start_hint`; `DefaultModelCheck.__init__` (line 69) takes
  only runtime, registry and alias. No test in
  `tests/unit/application/doctor/` asserts the hint of this branch on CPU
  (`git grep -n "cannot list the server" tests` shows no CPU case).
- **Public surface:** yes: the doctor `--help`/output hint text for the CPU
  backend changes. The user reads it at the gate.
- **Risk:** low: a constructor default keeps the CUDA text.
- **Proposed commit:** two commits: `tests: characterize the DefaultModelCheck
  list-failure hint` (tests-only), then `fix: DefaultModelCheck uses the
  backend start hint` (code-only, with the test flipped in a tests-only commit
  per principle 4 if the characterization pinned the old text).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** core-05.

### core-07: `DOCKER_MISSING` and three callable aliases copied across modules

- **Rule or principle:** 9 (third occurrence reached).
- **Where:**
  [ui.py:22-25,32,36,37](../../../src/crisol/application/ui.py#L22-L37),
  [runtime_recover.py:22-28](../../../src/crisol/application/runtime_recover.py#L22-L28),
  [doctor/ui_checks.py:16](../../../src/crisol/application/doctor/ui_checks.py#L16).
- **What is wrong:** `DOCKER_MISSING = "docker was not found. Install Docker
  and the Compose plugin (see docs/runtime.md)."` is byte-identical in `ui.py`
  and `runtime_recover.py`. `CommandRunner = Callable[[Sequence[str]], int]`
  and `FileCheck = Callable[[Path], bool]` are identical in both;
  `UrlProbe = Callable[[str], int | None]` is in `ui.py` and `ui_checks.py`.
  `runtime_recover` also copies the `UiController` shape on purpose (its
  docstring says so), so the third copy is by design but still a third copy.
- **Cost of keeping:** the install message and the runner types change in
  three places; `runtime_recover` already imports `runtime_control`, so a shared
  `docker_support` module has a natural place.
- **Benefit of changing:** about 14 lines fewer and one place for the message.
- **Churn:** `ui.py` 0, `runtime_recover.py` 1 commit since v0.9.0.
- **Proof:** `git grep -n "docker was not found" src` shows two hits
  (`ui.py:23`, `runtime_recover.py:23`); `git grep -n
  "^CommandRunner\|^FileCheck\|^UrlProbe" src` shows two, two and two.
- **Public surface:** no (text kept).
- **Risk:** low.
- **Proposed commit:** `refactor: one home for the docker message and runner aliases`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### core-08: `known_models` and `model_order` list the same models

- **Rule or principle:** 9 (the copies must change together).
- **Where:**
  [model_router.py:97-106](../../../src/crisol/application/model_router.py#L97-L106)
  (`known_models`: a frozenset of the default and every rule's `use`),
  [model_route.py:98-109](../../../src/crisol/application/model_route.py#L98-L109)
  (`model_order`: the same models, as an ordered, de-duplicated tuple).
- **What is wrong:** both build `(policy.default, *(rule.use for rule in
  policy.rules))`; one wraps it in a `frozenset`, the other in `dict.fromkeys`.
  A new way to pick a model (a rule field that names a fallback) would have to
  be added to both, or the dry run would print counts for a model the router
  does not know.
- **Cost of keeping:** two functions, two docstrings (about 22 lines).
- **Benefit of changing:** `known_models(policy)` becomes
  `frozenset(model_order(policy))`, or the reverse, with one definition.
- **Churn:** both files 2 commits since v0.9.0.
- **Proof:** sameness by file:line above; `git grep -n "known_models\|model_order"
  src tests` shows `known_models` used at `model_router.py:79` only and
  `model_order` at `model_route.py:84` only. What differs: order and set type.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: one model list for the router and the dry run`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### core-09: `choose_model` takes `has_tools` as a positional bool; docstring wraps broken

- **Rule or principle:** 7; CLAUDE.md docstring rule (wrapped to the line
  length).
- **Where:**
  [model_router.py:33-38](../../../src/crisol/application/model_router.py#L33-L38)
  (`has_tools: bool = False` as the fourth positional parameter),
  [model_router.py:15-26](../../../src/crisol/application/model_router.py#L15-L26)
  (`RequestFacts(size, prompt, has_tools)`),
  [model_router.py:44-50](../../../src/crisol/application/model_router.py#L44-L50)
  (ragged wrap: "The size rules ... The first rule" then a line break, then
  "whose conditions all hold wins." and "default is used."),
  [model_router.py:1-6](../../../src/crisol/application/model_router.py#L1-L6)
  and [model_route.py:1-8](../../../src/crisol/application/model_route.py#L1-L8)
  (module docstrings wrap early: "(Phase 12,\nADR-0038)" after 69
  characters of a 79 limit).
- **What is wrong:** a bare `bool` at the end of a signature reads
  `choose_model(policy, messages, loaded, True)` at a call site. All four
  callers already pass it by name or omit it
  (`entrypoints/cli/model_route.py:167`, `evals/auto.py:65`,
  `model_route.py:63`, `chat_auto.py:50`), so `*,` costs nothing. The
  docstring has a line of 5 words and a line of 6 where the paragraph should
  flow.
- **Cost of keeping:** a flipped argument is silent (a `bool` after a `str |
  None` loaded model); the wrap is noise in every reading.
- **Benefit of changing:** a keyword-only parameter makes the call site
  readable and the type checker reject a positional use.
- **Churn:** both files 2 commits.
- **Proof:** `git grep -n "choose_model(" src tests` lists 5 production calls
  and 4 test calls, all without a fourth positional argument. The wrap is
  quoted above.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor: keyword-only has_tools, fix the router docstrings`
  (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### core-10: Guards with no test, found by coverage

- **Rule or principle:** 4 (missing tests get a characterization commit), 6.
- **Where:**
  [chat_session.py:87](../../../src/crisol/application/chat_session.py#L87)
  (`route` without a router raises `ConfigError`),
  [chat_auto.py:71](../../../src/crisol/application/chat_auto.py#L71)
  (the loaded id is returned when the registry does not know it),
  [doctor/config_checks.py:149,178,181](../../../src/crisol/application/doctor/config_checks.py#L149)
  (a `models` value that is not a mapping, in two helpers),
  [model_edit.py:460-461](../../../src/crisol/application/model_edit.py#L460-L461)
  (the `ValueError` branch of `splice_checked`).
- **What is wrong:** these lines are documented behavior (see the
  `:raises ConfigError:` and the `_loaded` docstring "its id when the registry
  does not know it") that the fast suite never runs. `chat_auto.py:71` is the
  path a model started outside `models.yaml` takes in `--model auto`.
- **Cost of keeping:** a regression in these branches is not caught; the
  `model_edit.py` one guards the "files on disk unchanged" promise.
- **Benefit of changing:** five short tests; coverage of the area reaches
  100% apart from the `NotImplementedError` base lines.
- **Churn:** n/a (tests).
- **Proof:** `make review-hints` coverage table, rows `chat_auto.py ... 71`,
  `chat_session.py ... 87`, `doctor/config_checks.py ... 149, 178, 181`,
  `model_edit.py ... 460-461`; `git grep -n "no routing policy" tests` shows
  no hit.
- **Public surface:** no.
- **Risk:** low (no `src/` change).
- **Proposed commit:** `tests: cover the uncovered guards of chat and model edit`
  (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

## Rejected after reading

- **`matched_phrase` scans twice** (confirmed, not worth a commit):
  `rule_matches` ([model_router.py:157-159](../../../src/crisol/application/model_router.py#L157-L159))
  calls it to decide, then `rule_reason`
  ([model_router.py:190](../../../src/crisol/application/model_router.py#L190))
  calls it again for the text, only for the one winning rule. The second scan
  runs once per request, on a short tuple of phrases and a user prompt, so
  the cost is not measurable. Carrying the found phrase out of `rule_matches`
  changes its signature from `bool` to `str | None` and loses a clear name.
  Cost of the change is higher than the gain (principle 12). Leave as is.
- **`run_auto` ignores `against_builds`** (confirmed as a docs gap, in the
  evals slice): `EvalRunner.__init__` documents `against` and `reuse` with
  "Not used by `run_auto`"
  ([evals/runner.py:128,132,135](../../../src/crisol/application/evals/runner.py#L128-L135))
  but not `against_builds`, which `run_auto` also never reads
  (`git grep -n "_against_builds" src` shows `runner.py:147,289` only, both in
  the non-auto path). The fix is one docstring sentence, owned by the reader
  of `evals`; no code change.
- **`backend == "cpu"` branches** in `llama_swap_config.py:51,93`,
  `runtime_control.py:78`, `doctor/residency_checks.py:165` and the
  `Backend = "cuda"` defaults (7 signatures): each is one `if`, each in a
  different module for a different reason (config text, status line, doctor
  skip). A strategy object would be bigger than the branches. Rejected.
- **`render_licence_notice` / `CHECKED_LICENCES`** in `model_pull.py:41`: the
  list has two entries and `docs/licenses.md` is the source; a settings key
  would be a new public surface. Rejected.
- **`model_pull.DEFAULT_WINDOW` after `HeadWindow`** (`model_pull.py:78`) and
  `model_edit.py` saying "ordered classes, then functions" while defining
  constants first: order nits below the stop rule.
- **Unused code**: none survived (see the tools paragraph); the module
  `cpu_flags.py` has no dead constant (`git grep -n "DEFAULT_THREADS\|
  SHORT_GPU_FLAGS\|GPU_ONLY_FLAGS" src tests` shows every name used).
