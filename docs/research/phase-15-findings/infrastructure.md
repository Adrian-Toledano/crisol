# Infrastructure and fakes findings (Phase 15)

Scope: `src/crisol/infrastructure/**` including `fakes/` (tests read only as
evidence). Method: [../phase-9-method.md](../phase-9-method.md). Read by hand:
the code added or grown since v0.9.0 (`hardware/nvidia_smi.py`,
`modelstore/` licence methods, `registry/routing_reader.py`,
`registry/yaml_registry.py`, `files/safe_write.py`, `fakes/model_store.py`)
and the Phase 9 findings that are still open. `git diff v0.9.0 HEAD --stat`
for this area touches 7 files, +385/-16 lines. Tools run: a name-by-name
`git grep -w` sweep of every top-level def, class and constant of the area
over `src tests docs config Makefile deploy`, and `vulture` from an isolated
`uv run --isolated --frozen --with vulture` environment (its 60% hits on
public adapter classes are false positives: they are used from `bootstrap/`).

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| infra-01 | "Whole number, not a bool" is written eight times | 9 | no | low | S | refactor(infra): one `is_count` for the JSON and YAML readers (code-only) |
| infra-02 | `yaml_registry.parse_context_length` is `fields.parse_int` | 9 | no | low | S | refactor(registry): reuse `parse_int` for `context_length` (code-only) |
| infra-03 | `llamaswap/runtime.py` is a hub of helpers for three siblings | 8, 9 | no | low | S | refactor(llamaswap): move the shared HTTP helpers to their own module (code-only) |
| infra-04 | `modelstore/http_store.py` is a 703-line hub that `hub_store.py` imports from | 8, 7 | no | low | M | refactor(modelstore): move the file helpers both stores share (code-only) |
| infra-05 | `load_specs` has no caller in `src/`, only one test | 6 | no | low | S | refactor(registry): drop `load_specs` (tests-only first, then code-only) |
| infra-06 | The `Runner` alias is defined twice for `nvidia-smi` | 9 | no | low | S | refactor(sensors): import `Runner` from the detector (code-only) |
| infra-07 | `ExecRunner` alias sits between two classes and the functions | 7 | no | low | S | refactor(llamaswap): put the `ExecRunner` alias with the constants (code-only) |

Counts: 7 findings, 0 high, 0 medium, 7 low.

Top by value over cost: infra-01 (closes Phase 9 infra-06 and removes the
third to eighth copy), infra-02 (a plain duplicate), infra-03 (a Phase 9
finding, infra-04, still open).

Churn context: the area is stable. The most touched files named here are
`openai_compat/_wire.py` (9 commits), `registry/yaml_registry.py` (8) and
`registry/fields.py` (7); the rest have 2 to 5 commits. No `design.csv`
figure is quoted: none was read.

Phase 9 findings already done and not repeated: infra-01 (the shared
`remove_model_file` and `masked_error` now exist), infra-02 and infra-03
(`write_temp` and `mode_of` exist once, in
[atomic_write.py](../../../src/crisol/infrastructure/files/atomic_write.py#L54)),
infra-07 (`THROTTLE_COLUMN` has no hit). Proof: `git grep -n` of each name
shows one definition.

### infra-01: "Whole number, not a bool" is written eight times

- **Rule or principle:** 9 (do not repeat code; third copy), 7.
- **Where:**
  [_errors.py:97-105](../../../src/crisol/infrastructure/openai_compat/_errors.py#L97-L105),
  [_wire.py:302-311](../../../src/crisol/infrastructure/openai_compat/_wire.py#L302-L311),
  [fields.py:69](../../../src/crisol/infrastructure/registry/fields.py#L69),
  [yaml_registry.py:372](../../../src/crisol/infrastructure/registry/yaml_registry.py#L372),
  [config_reader.py:231](../../../src/crisol/infrastructure/llamaswap/config_reader.py#L231),
  [runtime.py:300](../../../src/crisol/infrastructure/llamaswap/runtime.py#L300),
  [served_models.py:142](../../../src/crisol/infrastructure/llamaswap/served_models.py#L142),
  [server_state.py:130](../../../src/crisol/infrastructure/llamaswap/server_state.py#L130).
- **What is wrong:** `is_count` is defined twice with the same body, once in
  `_errors.py` and once in `_wire.py` (`_stream.py` imports the `_wire`
  copy, `_errors.py` uses its own). Six more places inline
  `isinstance(x, bool) or not isinstance(x, int)`. The Python quirk that a
  bool is an int is re-decided in each. Example, `served_models.py:142`:
  `if isinstance(value, bool) or not isinstance(value, int) or value <= 0:`.
- **Cost of keeping:** a reader must re-check eight spots to be sure none
  forgets the bool case; a ninth reader (a new probe) copies one more.
- **Benefit of changing:** one 3-line function; about 14 lines removed (the
  duplicate docstring-carrying def) and the bool rule named at each site.
- **Churn:** `_wire.py` 9, `_errors.py` 5, `config_reader.py` 5,
  `runtime.py` 5.
- **Proof:** sameness. The two defs have the same body
  (`return isinstance(value, int) and not isinstance(value, bool)`,
  `_errors.py:105` and `_wire.py:311`), only the docstring differs.
  `git grep -n "isinstance(.*bool)" -- src/crisol/infrastructure` lists the
  six inline copies above (the `registry/routing_reader.py:188` hit checks
  for a bool value, not an int, and is not one). Phase 9 infra-06 found the
  first two; they were not merged.
- **Public surface:** no.
- **Risk:** low. Private helpers; the unit tests of each reader cover the
  bool case (for example `tests/unit/infrastructure/registry/test_yaml_registry.py`
  lines 175 and 179).
- **Proposed commit:** `refactor(infra): one is_count for the JSON and YAML
  readers`, code-only. Put it in `crisol.infrastructure.exec_result`-level
  neighbour module or a small `infrastructure/_json.py` (the owner picks the
  home; `domain` must not hold it, it is parsing, not a domain rule).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-02: `yaml_registry.parse_context_length` is `fields.parse_int`

- **Rule or principle:** 9 (the copies always change together), 5.
- **Where:**
  [yaml_registry.py:360-374](../../../src/crisol/infrastructure/registry/yaml_registry.py#L360-L374),
  [fields.py:56-71](../../../src/crisol/infrastructure/registry/fields.py#L56-L71),
  call site
  [yaml_registry.py:294](../../../src/crisol/infrastructure/registry/yaml_registry.py#L294).
- **What is wrong:** both functions return `None` for `None`, raise
  `ConfigError` for a bool or non-int, and otherwise return the value. The
  only difference is that the key name is a literal in one:
  `f"{where}: context_length must be int"` against
  `f"{where}: {name} must be int"`. `parse_int(where, "context_length",
  raw)` gives the identical message.
- **Cost of keeping:** 15 lines and a docstring to keep in step; `yaml_registry.py`
  already imports other helpers from `fields`.
- **Benefit of changing:** about 15 lines removed, one parse rule for
  integers in the registry.
- **Churn:** `yaml_registry.py` 8, `fields.py` 7.
- **Proof:** sameness (both bodies above). `git grep -n -w parse_context_length`
  gives the definition and the one call at `yaml_registry.py:294`; no test
  imports it. The tests check the message text
  (`test_yaml_registry.py:175,179`, "context_length must be int"), which the
  swap keeps.
- **Public surface:** no (the error text is unchanged).
- **Risk:** low.
- **Proposed commit:** `refactor(registry): reuse parse_int for
  context_length`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-03: `llamaswap/runtime.py` is a hub of helpers for three siblings

- **Rule or principle:** 8 (a module everything imports), 9.
- **Where:**
  [runtime.py:178-324](../../../src/crisol/infrastructure/llamaswap/runtime.py#L178-L324),
  imports in
  [deep_probes.py:18-23](../../../src/crisol/infrastructure/llamaswap/deep_probes.py#L18-L23),
  [served_models.py:23-31](../../../src/crisol/infrastructure/llamaswap/served_models.py#L23-L31),
  [server_state.py:25-29](../../../src/crisol/infrastructure/llamaswap/server_state.py#L25-L29).
- **What is wrong:** 147 of the 324 lines of `runtime.py` are module-level
  helpers (`domain_error`, `with_client`, `server_root`, `unload_path`,
  `error_from_response`, `read_list`, `to_running_model`, `read_text`), and
  the three sibling modules import `API_SUFFIX`, `LIST_TIMEOUT`,
  `domain_error`, `server_root`, `with_client`, `error_from_response`,
  `read_list` and `read_text` from it. The adapter class is the small part
  of its own module. The transport-error mapping
  `except (httpx.HTTPError, httpx.InvalidURL)` is also written at
  `runtime.py:79,171`, `served_models.py:74`, `deep_probes.py:125`
  (and `server_state.py:82` for its own purpose), each needing
  `domain_error` or a literal tuple.
- **Cost of keeping:** a change to the shared error text or the client rule
  edits the adapter module that the three siblings depend on; fan-in 3 from
  one module plus `bootstrap`.
- **Benefit of changing:** `runtime.py` back to about 180 lines (the class);
  one named place (for example `llamaswap/_http.py`) for the helpers. Same
  as Phase 9 infra-04, which is still open.
- **Churn:** `runtime.py` 5, `served_models.py` 4, `server_state.py` 2.
- **Proof:** `git grep -n -A6 "from crisol.infrastructure.llamaswap.runtime
  import" -- llamaswap` lists the three importing siblings and the names
  above; `grep -n "^def \|^class " runtime.py` places the helpers at lines
  178-311.
- **Public surface:** no.
- **Risk:** low. Moves only. Keep the names importable from `runtime` or
  update the three imports and `bootstrap/ports.py` in the same commit; the
  import-linter contracts do not change (same package).
- **Proposed commit:** `refactor(llamaswap): move the shared HTTP helpers to
  their own module`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-04: `modelstore/http_store.py` is a 703-line hub that `hub_store.py` imports from

- **Rule or principle:** 8, 7 (size and first screen), 9.
- **Where:**
  [http_store.py:311-703](../../../src/crisol/infrastructure/modelstore/http_store.py#L311-L703),
  [hub_store.py:45-57](../../../src/crisol/infrastructure/modelstore/hub_store.py#L45-L57).
- **What is wrong:** `http_store.py` holds the HTTP adapter (lines 57-217)
  and 30 module functions, most of them not HTTP at all: `list_model_files`,
  `remove_model_file`, `is_complete`, `done_progress`, `verify`,
  `verify_part`, `hash_file`, `prepare_part`, `replace_file`. The other
  adapter, `hub_store.py`, imports 11 of them (`auth_headers`,
  `default_client`, `done_progress`, `is_complete`, `list_model_files`,
  `masked_error`, `raise_for_status`, `read_prefix`, `remove_model_file`,
  `verify`, `verify_part`). The licence methods added since v0.9.0 (+56
  lines here, +33 in `hub_store.py`) grew the file past the point where
  its name says what it contains.
- **Cost of keeping:** the module is the largest in `infrastructure/`
  (703 lines; the next is `gguf/reader.py` at 552). The hub store depends on
  a sibling adapter instead of on a shared module, so changing the HTTP
  adapter risks the library adapter.
- **Benefit of changing:** `http_store.py` falls to about 330 lines;
  the dependency between the two adapters goes away.
- **Churn:** `http_store.py` 5, `hub_store.py` 5.
- **Proof:** `grep -n "^def \|^class " modelstore/http_store.py` (31
  entries); the import list above from `hub_store.py:45-57`. The nine file
  helpers named above do not mention `httpx`.
- **Public surface:** no.
- **Risk:** low. The contract tests in `tests/contracts/test_model_store.py`
  run against the fake and both adapters, so a move that breaks a name fails
  them.
- **Proposed commit:** `refactor(modelstore): move the file helpers both
  stores share`, code-only. Tests that import a helper from `http_store`
  would change in a separate tests-only commit if there are any (not
  checked here).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### infra-05: `load_specs` has no caller in `src/`, only one test

- **Rule or principle:** 6 (code that no use path reaches).
- **Where:**
  [yaml_registry.py:163-174](../../../src/crisol/infrastructure/registry/yaml_registry.py#L163-L174),
  test use `tests/unit/deploy/test_runtime_files.py:22,313`.
- **What is wrong:** `load_specs(path)` is `build_specs(path,
  read_document(path))`. `YamlModelRegistry` and `routing_reader` call
  `build_specs` and `read_document` directly. Only a deploy test uses it.
- **Cost of keeping:** 12 lines and a public name that suggests a
  production entry point.
- **Benefit of changing:** 12 lines removed, one way to read the file.
- **Churn:** `yaml_registry.py` 8.
- **Proof:** `git grep -n -w load_specs` gives the definition, the test
  import and call, and one walkthrough mention
  (`docs/walkthrough/phase-3-checkpoint-a-registry-and-open-webui.md:52`).
  The sweep of every top-level name of the area found no other name with
  one hit in `src/`. The test could use
  `YamlModelRegistry(path).list()` instead.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** two commits in order: `test(deploy): read the models
  file through YamlModelRegistry` (tests-only), then `refactor(registry):
  drop load_specs` (code-only). The owner may prefer to keep it as a test
  helper; then no change.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-06: The `Runner` alias is defined twice for `nvidia-smi`

- **Rule or principle:** 9, 8.
- **Where:**
  [nvidia_smi.py:21](../../../src/crisol/infrastructure/hardware/nvidia_smi.py#L21),
  [nvidia_smi_sensor.py:21](../../../src/crisol/infrastructure/sensors/nvidia_smi_sensor.py#L21),
  import at
  [nvidia_smi_sensor.py:19](../../../src/crisol/infrastructure/sensors/nvidia_smi_sensor.py#L19).
- **What is wrong:** both modules declare
  `Runner = Callable[[Sequence[str], float], str]`. The sensor already
  imports `parse_rows` and `run_command` from the detector, so it depends on
  the detector and still redefines the type of `run_command`.
- **Cost of keeping:** two lines and two imports; small. The weight is the
  hidden coupling: the type of one function is declared in two places.
- **Benefit of changing:** one declaration; the sensor imports `Runner`
  beside `run_command`.
- **Churn:** `nvidia_smi.py` 5, `nvidia_smi_sensor.py` 2.
- **Proof:** sameness (same text at the two lines;
  `git grep -n "Runner = " -- src/crisol/infrastructure` lists exactly these
  two besides the unrelated `ExecRunner`).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor(sensors): import Runner from the detector`,
  code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-07: `ExecRunner` alias sits between two classes and the functions

- **Rule or principle:** CLAUDE.md "Python files are ordered: constants,
  classes, functions, then tests"; 7.
- **Where:**
  [validate.py:77](../../../src/crisol/infrastructure/llamaswap/validate.py#L77).
- **What is wrong:** `ExecRunner = Callable[[Sequence[str], str],
  ExecResult]` comes after the `WriteOutcome` class and before the
  functions. It is the only top-level assignment in `infrastructure/` that
  follows a class.
- **Cost of keeping:** a reader looking for the module's types in the
  constants block does not find it. Small.
- **Benefit of changing:** the order rule holds for the whole area.
- **Churn:** `validate.py` 2.
- **Proof:** a script over every `infrastructure/**/*.py` file (AST, top
  level order constant < class < function) reported only this line:
  `validate.py 77 Assign`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor(llamaswap): put the ExecRunner alias with
  the constants`, code-only. Can ride with infra-03 if both touch
  `llamaswap/`.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (shares a package with infra-03, so run them in turn).

## Checked and not findings

- **Function length and nesting:** an AST scan over the area found no
  function body of 30 or more lines (longest: `build_spec`, 33) and no
  function with control-flow depth 4 or more. Nothing to propose.
- **Fakes against their ports:** `FakeModelStore` has `licence` and
  `seed_licence` and the contract test
  `tests/contracts/test_model_store.py:430-469` runs them against the fake
  and both adapters (the fake returns the seeded tag as given while the
  adapters lower-case it; the contract seeds lower-case tags, so the
  difference is unseen but harmless). Every port in `domain/ports.py` has
  its fake except `ModelStore`'s two real adapters and `EditorIntegration`,
  which have real adapters only, as the plan says. `FakeDeepProbes`,
  `FakeServedModels` and `FakeModelStore` are not in `fakes/__init__.py`
  `__all__` and are imported by module path; that is consistent with
  their users (`bootstrap/models.py:36`) and not worth a commit.
- **CPU backend and no-GPU profile:** `NvidiaSmiDetector(use_gpu=False)`
  is a 2-line branch (`nvidia_smi.py:77`); the call site is
  `bootstrap/ports.py:118`. No duplication. `NvidiaSmiSensor` has no flag
  because `bootstrap/tune.py:155` replaces it on the CPU backend.
- **`gpu_from_row(..., known: bool = True)`** default is used only by one
  test (`test_nvidia_smi.py:567`). Four lines of risk; not worth a commit.
- **A short compute-apps row** raises `ValueError` in `group_processes`,
  which `_detect_gpus` catches as a whole, so the GPUs are dropped instead
  of kept with `compute_known=False`. This is a behavior question, outside
  this review; noted for the owner. Real `nvidia-smi` prints three fields
  or none, so it is unlikely.
- **Module docstrings** start with text on the opening-quote line in every
  `infrastructure` module (for example `routing_reader.py:1`), which the
  CLAUDE.md docstring rule would put on its own line. It is uniform across
  the area, and a mass edit costs more than it gives; the owner may rule
  the rule to be for functions only.
- **`routing_reader.py`** (214 lines, new): `parse_flag` and
  `parse_optional_flag` could live beside `parse_int` in `fields.py`, but
  they have one user, so no third copy exists. Left.
- **Optional HTTP client** ("use the given client or open my own", Phase 9
  infra-05): still four forms (`runtime.py:65` and `:208`,
  `compose/probes.py:29`, `provider.py:65`, `http_store.py:319`), but each
  has a different timeout and the first three differ in shape; the gain is
  smaller than at Phase 9. Not repeated.
- **Vulture and name sweep:** no top-level name of the area has fewer than
  two hits across `src tests docs config Makefile deploy`; only
  `load_specs` has a single `src/` hit (infra-05).

Stop rule applied: the next candidates (typing aliases, comment wording) cost
more than they save.
