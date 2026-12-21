# Application core findings

Scope: the top-level modules of `src/crisol/application/*.py` and
`src/crisol/application/doctor/**` (27 files, 4,964 lines). Read in full:
`model_edit`, `model_remove`, `model_pull`, `model_apply`, `model_list`,
`model_show`, `model_catalog`, `model_names`, `fit_check`, `editor_entries`,
`agent_context`, `launch_command`, `llama_swap_config`, `runtime_control`,
`ui`, `chat_session`, `safe_write`, `copilot_instructions` and every doctor
module. Method: [../phase-9-method.md](../phase-9-method.md).

Churn of the area (commits touching the file, `git log --name-only`):
`model_remove` 8, `model_edit` 8, `ui` 6, `model_apply` 5, `doctor/ui_checks`
5, `doctor/model_checks` 5, `doctor/editor_checks` 5. No file is both large
and hot enough to justify a split on size alone; the two largest
(`model_edit` 544 lines, `model_remove` 541) are about half docstrings.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| app-core-01 | KV bytes-per-element table exists twice | 9, 5 | no | low | S | refactor: one KV cache bytes-per-element table |
| app-core-02 | Apply helpers and shared constants live in `model_edit` | 3, 8 | no | low | S | refactor: move the apply helpers out of model_edit |
| app-core-03 | MiB/GiB constants and size formatting in five places | 9, 8 | no | low | S | refactor: one home for MiB, GiB and size text |
| app-core-04 | Doctor repeats skip results, hints and the editor entries guard | 9, 7 | no | low | S | refactor: share doctor skip results and the generated-entries guard |
| app-core-05 | Lookup of a base model by runtime id written three times here | 9 | no | low | S | refactor: one find-base lookup for add, set and remove |
| app-core-06 | Same `ValueError` to `ModelEditError` wrapper written four times | 9 | no | low | S | refactor: one layout-error wrapper for model edit and remove |
| app-core-07 | Preset id split by hand, and `PRESET_SEPARATOR` means two things | 9, 7 | no | low | S | refactor: use ModelId and rename the display separator |
| app-core-08 | `ChatSession.reset` has no production caller | 6, 5 | no | low | S | refactor: remove ChatSession.reset (needs the user's say) |
| app-core-09 | `llama_swap_config` writes YAML inside the application layer | 3 | no | medium | M | decision only: record it, move later with a tools field |

## Findings

### app-core-01: KV bytes-per-element table exists twice

- **Rule or principle:** 9 (the copies must change together: a new cache type
  must be added to both), 5.
- **Where:**
  [fit_check.py:38-43](../../../src/crisol/application/fit_check.py#L38-L43)
  (`BYTES_PER_ELEMENT`, 3 types) and
  [fit_check.py:169-186](../../../src/crisol/application/fit_check.py#L169-L186)
  (`compute_kv_bytes`);
  [tuning/kv_estimate.py:23-34](../../../src/crisol/application/tuning/kv_estimate.py#L23-L34)
  (`CACHE_TYPE_BYTES`, 9 types) and
  [tuning/kv_estimate.py:73-86](../../../src/crisol/application/tuning/kv_estimate.py#L73-L86)
  (`side_bytes`).
- **What is wrong:** both modules hold a `(numerator, denominator)` table by
  llama.cpp type name and multiply `elements * numerator // denominator`.
  `fit_check` keys `"f16": (2, 1)`, `"q8_0": (34, 32)`, `"q4_0": (18, 32)`;
  `kv_estimate` has the same three entries plus six more. The KV math has
  three consumers (`fit_check`, `tuning/free_vram.py:15`,
  `tuning/run_one.py:32`) and two tables.
- **Cost of keeping:** a new KV type (for example `q5_0` in `model pull`)
  needs two edits and only one is obvious; the two can drift and then
  `model pull` says "fits" while `tune` says otherwise.
- **Benefit of changing:** one table, about 8 lines less in `fit_check`
  (table, `.value` lookup and the comment).
  Design metric: files per change for "support a cache type" 2 to 1.
- **Churn:** `fit_check.py` 4, `kv_estimate.py` 2.
- **Proof (sameness):** `fit_check.py:38-43` against
  `kv_estimate.py:24-34`: identical values for the three shared keys;
  `kv_estimate` also has f32, bf16, q5_1, q5_0, q4_1, iq4_nl. The one
  difference is the padding: `fit_check.compute_kv_bytes` pads the context
  (`padded_context`, line 183), `kv_estimate.kv_bytes` takes it as given
  (its docstring, lines 13-16). `git grep -nw BYTES_PER_ELEMENT -- src
  tests`: only `fit_check.py` (the docs walkthrough
  `docs/walkthrough/phase-4-checkpoint-a-model-store-and-config-generator.md:149`
  names it in prose). `git grep -nw CACHE_TYPE_BYTES -- src tests`: only
  `kv_estimate.py`. Tests `tests/unit/application/test_fit_check.py:123-130`
  pin the exact values for f16, q8_0 and q4_0, so they keep the behavior.
- **Public surface:** no.
- **Risk:** low. Tests pin the three values.
- **Proposed commit:** `refactor: one KV cache bytes-per-element table`,
  code-only: `compute_kv_bytes` calls `side_bytes(elements,
  cache_type.value)` from `kv_estimate` (application to application, allowed;
  where the table lives, `kv_estimate` or a small neutral module, is the
  owner of the tuning area's call) and the `BYTES_PER_ELEMENT` table goes.
  Mutation survivors of `fit_check` must not grow.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none. Touches the tuning area's file only to import from it.

### app-core-02: Apply helpers and shared constants live in `model_edit`

- **Rule or principle:** 3 (cohesion of layers inside application), 8 (a hub
  with fan-in 16), 2.
- **Where:** `generate_checked`
  [model_edit.py:460-478](../../../src/crisol/application/model_edit.py#L460-L478),
  `reload_hint`
  [model_edit.py:496-511](../../../src/crisol/application/model_edit.py#L496-L511),
  `migration_note`
  [model_edit.py:514-525](../../../src/crisol/application/model_edit.py#L514-L525),
  `config_line`
  [model_edit.py:528-544](../../../src/crisol/application/model_edit.py#L528-L544);
  the constants `COMPOSE_FILE_NAME` and `APPLY_HINT`
  ([model_edit.py:26-29](../../../src/crisol/application/model_edit.py#L26-L29));
  the import at
  [model_edit.py:20](../../../src/crisol/application/model_edit.py#L20).
- **What is wrong:** the module docstring says `model add|set` never touch
  the llama-swap config, yet 70 lines of the file render and generate that
  config, for `model apply` alone. `model_apply.py:21-28` imports seven names
  from `model_edit`. `COMPOSE_FILE_NAME` is a deploy file name used by
  `doctor/residency_checks.py:12` and `bootstrap.py:31`, found by reading the
  model-edit module. Because of the `generate_llama_swap_config` import,
  everything that imports `model_edit` (fan-in 16 over src and tests, among
  them `tuning/apply_gate.py`, `tuning/named_preset.py`,
  `tuning/scratch_preset.py`, `tuning/tune_parts.py`) also imports
  `llama_swap_config` and PyYAML.
- **Cost of keeping:** a change to the apply text edits the module that
  every edit, remove and tuning path depends on; it is the file churn
  leader (8 commits) with the most callers.
- **Benefit of changing:** `model_edit` drops from 544 to about 470 lines
  and stops importing `llama_swap_config` and `yaml`; the apply text moves
  next to its only caller. Files per change for "change the apply message":
  2 (edit plus apply) to 1.
- **Churn:** `model_edit.py` 8, `model_apply.py` 5.
- **Proof (absence of other users):** `git grep -nw "generate_checked" --
  src tests`: `model_edit.py` (def) and `model_apply.py:25,117` only.
  `git grep -nw "config_line\|reload_hint\|migration_note" -- src tests`:
  `model_edit.py` (defs) and `model_apply.py:24-27,180-183` only; no test
  imports them (`git grep -n "generate_checked\|config_line\|reload_hint\|
  migration_note" -- tests`: no hits), so existing tests stay untouched.
  `ConfigWrite` stays in `model_edit` because `EditTools.write_config`
  (line 117) names it.
- **Public surface:** no (Python names; the printed text is unchanged and
  compared before and after).
- **Risk:** low: pure moves, tests exercise the text through `model_apply`.
- **Proposed commit:** `refactor: move the apply helpers out of model_edit`,
  code-only. `COMPOSE_FILE_NAME` can move with them only if its two other
  users are repointed; leave that decision to the owner (it touches
  `bootstrap.py`, area `bootstrap`).
- **Expected effect on execution time:** possible, small: the `yaml` import
  leaves the import path of commands that need `model_edit` but not the
  generator. Measure with the `crisol perf` startup probe, not guessed.
- **Effort:** S.
- **Depends on:** none.

### app-core-03: MiB/GiB constants and size formatting in five places

- **Rule or principle:** 9 (third occurrence), 8 (internal: `model_pull` and
  `model_show` import a table renderer for text helpers).
- **Where:**
  [fit_check.py:21](../../../src/crisol/application/fit_check.py#L21) and
  [fit_check.py:211-221](../../../src/crisol/application/fit_check.py#L211-L221)
  (`MIB`, `mib`);
  [model_pull.py:28-34](../../../src/crisol/application/model_pull.py#L28-L34)
  (`MIB`, `GIB`, `SIZE_UNITS`);
  [model_list.py:9-10](../../../src/crisol/application/model_list.py#L9-L10)
  (`MIB = 2**20`, `GIB = 2**30`) and
  [model_list.py:123-134](../../../src/crisol/application/model_list.py#L123-L134)
  (`format_size`); outside this area `tuning/free_vram.py:19` and
  `tuning/run_one.py:59` (`MIB = 1024**2`).
- **What is wrong:** `MIB` is defined five times (three here, two in
  tuning), `GIB` twice, in two spellings (`1024**2`, `2**20`). Size text is
  written by `fit_check.mib` (whole MiB) and `model_list.format_size`
  (MiB or GiB, one decimal). `model_pull.py:21` and `model_show.py:6-10`
  import `format_size`, `format_optional` and `format_ttl` from `model_list`,
  so a use case (`pull`) depends on the renderer of another command.
- **Cost of keeping:** a change of unit text or of a constant is a hunt; the
  import graph says `model_pull` needs `model_list` and `model_catalog`
  though it needs only one function.
- **Benefit of changing:** four constants and one formatter less; `model_pull`
  and `model_show` depend on a small leaf module instead of `model_list`.
- **Churn:** `model_list.py` 3 (not in the hot list), `model_pull.py` 3.
- **Proof (sameness):** `git grep -n "1024\*\*\|1024 \*\|2\*\*20\|2\*\*30" --
  src`: `fit_check.py:21`, `model_pull.py:28-29`, `model_list.py:9-10`,
  `tuning/free_vram.py:19`, `tuning/run_one.py:59`,
  `infrastructure/hardware/nvidia_smi.py:214` (a different use, MB to
  bytes), `infrastructure/modelstore/http_store.py:46` (chunk size, not a
  unit). `git grep -nw format_size -- src`: `model_list.py` (def and
  use), `model_pull.py:21,209,252,287,288`, `model_show.py:9,83`.
- **Public surface:** no (text is unchanged; compare before and after).
- **Risk:** low.
- **Proposed commit:** `refactor: one home for MiB, GiB and size text`,
  code-only: a leaf module in `application` (or `domain`, stdlib only) with
  `MIB`, `GIB`, `format_size`; `model_list` re-exports nothing (callers are
  repointed). The tuning copies are named here and left to that area's
  reader.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (tuning duplicates are the other area's).

### app-core-04: Doctor repeats skip results, hints and the editor entries guard

- **Rule or principle:** 9 (copies that must change together), 7.
- **Where:**
  [server_checks.py:10](../../../src/crisol/application/doctor/server_checks.py#L10)
  and
  [editor_checks.py:35](../../../src/crisol/application/doctor/editor_checks.py#L35)
  (the same up command);
  [server_checks.py:85-87](../../../src/crisol/application/doctor/server_checks.py#L85-L87)
  and
  [residency_checks.py:21-23](../../../src/crisol/application/doctor/residency_checks.py#L21-L23)
  (the same skip result);
  [ui.py:37](../../../src/crisol/application/ui.py#L37) and
  [ui_checks.py:16](../../../src/crisol/application/doctor/ui_checks.py#L16)
  (`UrlProbe`);
  [editor_checks.py:163-171](../../../src/crisol/application/doctor/editor_checks.py#L163-L171)
  and
  [editor_checks.py:349-355](../../../src/crisol/application/doctor/editor_checks.py#L349-L355)
  (the entries guard).
- **What is wrong:** four small copies.
  1. `START_HINT` and `UP_HINT` are the string
     `"docker compose -f deploy/runtime/compose.yaml up -d"` twice.
  2. `CheckResult(Status.WARN, "skipped: server not reachable", None)` is
     built inline in `DefaultModelCheck.run` and again as `SERVER_SKIPPED`.
     Other "skipped" results are named constants (`FAKE_SKIPPED`,
     `NOT_READ`, `NOT_CHECKED`, `NO_MODEL`, `NO_PRESET`): six constants for
     one idea, in six places.
  3. `UrlProbe = Callable[[str], int | None]` is declared in `ui.py` and in
     `ui_checks.py`, which already imports `UI_URL` from `ui`.
  4. `ListedEntriesCheck.run` and `EditorAgentContextCheck.run` both call
     `editor_entries(registry, shared, include_presets=True)` inside
     `try/except ValueError` and build the same WARN
     `"cannot list the generated models: {error}"`. Also
     `EditorAgentContextCheck` inherits `ListedEntriesCheck` but overrides
     `run` and never uses `judge`; the inherited `judge` raises
     `NotImplementedError` (editor_checks.py, base class), so the subclass
     only borrows `__init__`.
- **Cost of keeping:** changing the start command (a Compose path rename)
  is two edits in two files the doctor lists; the two entry guards must
  keep the same message by hand.
- **Benefit of changing:** about 20 lines less; one WARN text per cause.
- **Churn:** `editor_checks.py` 5, `server_checks.py` 3, `residency_checks.py`
  4, `ui_checks.py` 5.
- **Proof (sameness):** `git grep -n "compose.yaml up -d" -- src`:
  `server_checks.py:10`, `editor_checks.py:35`, no other hit (the
  `ui_checks.UP_HINT` text is different). `git grep -n "server not
  reachable" -- src`: `server_checks.py:86`, `residency_checks.py:22`.
  `git grep -n "UrlProbe =" -- src`: `ui.py:37`, `ui_checks.py:16`. The two
  guards differ only by `except` position and the return that follows
  (`self.judge(...)` vs the agent check), the message is character-equal.
  `git grep -n "^APPLY_HINT" -- src`: `model_edit.py:27` and
  `editor_checks.py:36` hold two different texts under one name (not a
  duplicate, a collision a reader can confuse; rename the doctor one
  `RELOAD_HINT` in the same commit).
- **Public surface:** no (doctor messages must stay byte-equal).
- **Risk:** low. Doctor tests assert the messages.
- **Proposed commit:** `refactor: share doctor skip results and the
  generated-entries guard`, code-only: constants into `doctor/check.py`
  (`SERVER_SKIPPED`, `UP_COMMAND`), `UrlProbe` imported from `ui`, one
  function `generated_entries(source)` returning the entries or the WARN.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### app-core-05: Lookup of a base model by runtime id written three times here

- **Rule or principle:** 9 (third occurrence).
- **Where:**
  [model_catalog.py:61-76](../../../src/crisol/application/model_catalog.py#L61-L76)
  (`find_entry`),
  [model_edit.py:191-203](../../../src/crisol/application/model_edit.py#L191-L203)
  (`find_base`),
  [model_remove.py:187-203](../../../src/crisol/application/model_remove.py#L187-L203)
  (`find_registered`); and the `unknown_model` pair
  [model_edit.py:428-441](../../../src/crisol/application/model_edit.py#L428-L441),
  [model_remove.py:206-218](../../../src/crisol/application/model_remove.py#L206-L218).
- **What is wrong:** three loops `for spec in specs: if spec.runtime_id ==
  base_id: return spec`, differing in the miss: `None`, raises
  `ModelEditError`, raises `ModelNotFound`. Two `unknown_model` functions
  with the same name and different texts (`set` mentions `model add`,
  `remove` does not). `model_remove` and `model_edit` also both define
  `plan_base` and `plan_preset`, with different meanings.
- **Cost of keeping:** the "no such model" wording and rule are tuned in
  several places; the same two function names mean different things in two
  sibling modules.
- **Benefit of changing:** about 25 lines less; one lookup.
- **Churn:** `model_edit.py` 8, `model_remove.py` 8.
- **Proof (sameness):** `git grep -n "runtime_id == \|\.runtime_id != " --
  src`: 10 hits, of which `model_catalog.py:74`, `model_edit.py:201`,
  `model_remove.py:201` are this loop; the rest are other areas
  (`infrastructure/registry/yaml_registry.py:104`,
  `entrypoints/cli/bench_models.py:75`, and others). The two
  `unknown_model` texts differ on purpose (the `set` one advertises `add`);
  a shared lookup must keep the texts as the callers pass them.
- **Public surface:** no (error text kept byte-equal).
- **Risk:** low.
- **Proposed commit:** `refactor: one find-base lookup for add, set and
  remove`, code-only; `model_edit.find_base` and `model_remove.
  find_registered` call one function in `model_catalog` and keep their own
  messages.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** app-core-06 can go in the same series, not the same commit.

### app-core-06: Same `ValueError` to `ModelEditError` wrapper written four times

- **Rule or principle:** 9 (the "cannot edit models.yaml" message must change
  together in two places).
- **Where:**
  [model_edit.py:443-458](../../../src/crisol/application/model_edit.py#L443-L458)
  (`splice_checked`),
  [model_edit.py:460-478](../../../src/crisol/application/model_edit.py#L460-L478)
  (`generate_checked`),
  [model_edit.py:181-188](../../../src/crisol/application/model_edit.py#L181-L188)
  (the `try` in `plan_edit`),
  [model_remove.py:466-484](../../../src/crisol/application/model_remove.py#L466-L484)
  (`delete_checked`).
- **What is wrong:** each is `try: return call() except ValueError as error:
  raise ModelEditError(f"<prefix>: {error}") from error`. `splice_checked`
  and `delete_checked` use the identical prefix `"cannot edit models.yaml"`.
- **Cost of keeping:** a fifth edit operation copies the block again; the
  message is already in two files.
- **Benefit of changing:** about 15 lines less; with a prefix argument one
  helper serves all four.
- **Churn:** as app-core-05.
- **Proof (sameness):** `git grep -n "except ValueError as error"
  -- src/crisol/application/model_edit.py src/crisol/application/model_remove.py
  src/crisol/application/model_apply.py`: 3 in `model_edit.py`, 1 in
  `model_remove.py`, none in `model_apply.py`. Prefixes: `cannot edit
  models.yaml` x2 (identical), `cannot generate the llama-swap config`,
  `invalid value for '<id>'`.
- **Public surface:** no (text kept).
- **Risk:** low.
- **Proposed commit:** `refactor: one layout-error wrapper for model edit
  and remove`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### app-core-07: Preset id split by hand, and `PRESET_SEPARATOR` means two things

- **Rule or principle:** 9, 7 (readability: one name, one meaning).
- **Where:**
  [agent_context.py:96](../../../src/crisol/application/agent_context.py#L96),
  [agent_context.py:134](../../../src/crisol/application/agent_context.py#L134)
  (`entry.model_id.split(":", 1)[0]`);
  [editor_entries.py:35](../../../src/crisol/application/editor_entries.py#L35)
  (`PRESET_SEPARATOR = " · "`) against
  [domain/models.py:9](../../../src/crisol/domain/models.py#L9)
  (`PRESET_SEPARATOR = ":"`).
- **What is wrong:** `agent_context` hardcodes the `:` that
  `domain.models.PRESET_SEPARATOR` and `ModelId.base` own. Separately,
  `editor_entries.py` defines a module constant with the same name for the
  display text `"Qwen3 8B · long"`, while `model_names.py:9` imports the
  domain one under that name. A grep for the name finds two meanings.
- **Cost of keeping:** the id grammar (ADR-0027) is in three places; a
  reader greps the name and sees two values.
- **Benefit of changing:** the id grammar is read from one place; the
  display constant gets its own name (`DISPLAY_PRESET_SEPARATOR`).
- **Churn:** `agent_context.py` 4, `editor_entries.py` 4.
- **Proof:** `git grep -n 'split(":"' -- src/crisol/application`: the two
  lines in `agent_context.py`. `git grep -n PRESET_SEPARATOR -- src`: 8
  files; `editor_entries.py:35` is the only different value.
- **Public surface:** no (the display name is unchanged).
- **Risk:** low.
- **Proposed commit:** `refactor: read the base id through ModelId and
  rename the display separator`, code-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### app-core-08: `ChatSession.reset` has no production caller

- **Rule or principle:** 6 (code no use path reaches is a removal
  candidate; the user decides), 5.
- **Where:**
  [chat_session.py:115-121](../../../src/crisol/application/chat_session.py#L115-L121)
  (`reset`).
- **What is wrong:** the method clears the turns; nothing in the program
  calls it.
- **Cost of keeping:** a method and one test
  (`tests/unit/application/test_chat_session.py:445-459`) to maintain.
- **Benefit of changing:** about 12 lines (method and test) less. Small.
- **Churn:** `chat_session.py` 2.
- **Proof (absence):** `git grep -n "\.reset()" -- src`: no hits;
  `git grep -nw reset -- src/crisol/entrypoints/cli/chat.py`: no hits (the
  chat loop has no reset command); `git grep -n "\.reset(" -- tests`: the one
  test. `docs/`, `README.md`, `CHANGELOG.md`: no mention of a chat reset
  (`git grep -n -i "chat.*reset\|/reset" -- docs README.md CHANGELOG.md`:
  no hit). The test reaches it, so a coverage hint would not flag it. Not
  part of deferred work (Phase 8) as far as the plan shows.
- **Public surface:** no (not a command; a Python method).
- **Risk:** low.
- **Proposed commit:** two commits, in this order, because of principle 4:
  `test: drop the reset test of ChatSession` (tests-only; no other test
  keeps that behavior, which is why the user must approve) then
  `refactor: remove ChatSession.reset` (code-only). If the user wants a
  `/reset` in the chat loop later, keep it.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none. Needs the user's say.

### app-core-09: `llama_swap_config` writes YAML inside the application layer

- **Rule or principle:** 3 (a boundary the linter cannot see), 8.
- **Where:**
  [llama_swap_config.py:13](../../../src/crisol/application/llama_swap_config.py#L13)
  (`import yaml`), the `BlockDumper` and `yaml.dump` call
  ([llama_swap_config.py:23-77](../../../src/crisol/application/llama_swap_config.py#L23-L77));
  contract at `pyproject.toml:108-114` ("Application depends only on
  domain").
- **What is wrong:** the contract forbids `httpx` and `fastapi` in
  `application` but not `yaml`, so a YAML serializer with a custom dumper
  class sits next to use cases, while every other YAML reader and writer is
  in `infrastructure` (`registry/yaml_writer.py`,
  `llamaswap/config_reader.py`) or `config`. The comment of the contract
  and CLAUDE.md say the application layer depends on domain only.
- **Cost of keeping:** a second place where a format library is allowed;
  a reader of the contract is misled. Weight: low, the function is pure and
  well tested.
- **Benefit of changing:** the contract states what the code does. Moving it
  would need the generator injected (a `generate` function in `EditTools`
  or `ApplyTools`), which is wiring in `bootstrap.py` and touches the tests'
  tools; that is more than a refactor of this area.
- **Churn:** `llama_swap_config.py` 1 (stable).
- **Proof:** `git grep -n "^import yaml" -- src/crisol/application`: only
  `llama_swap_config.py:13`. Callers: `git grep -n generate_llama_swap_config
  -- src`: `model_edit.py:20,474` only (after app-core-02, `model_apply`).
- **Public surface:** no (the generated config text must stay byte-equal).
- **Risk:** medium: the YAML text is an I/O format; a change must be proven
  by comparing the generated file before and after.
- **Proposed commit:** none now. Record the decision: either add `yaml` to
  the forbidden list's allow-reason in an ADR note ("pure text generation is
  allowed in application"), or inject the generator later. The user
  decides; it is a two-way door.
- **Expected effect on execution time:** none.
- **Effort:** M (move) or S (record).
- **Depends on:** app-core-02.

## Considered and rejected (principle 1)

- **User-facing wording with `crisol ...` commands and `--flags` inside
  application modules** (for example `model_edit.py` 13 lines,
  `model_remove.py` 10, `model_pull.py` 7). The linter cannot see it and it
  is a boundary smell. Rejected: these modules are the "render the text, test
  it without Typer" layer by design (their docstrings say so); moving the
  strings to the entrypoints would spread each message over two files and
  cost more per change than it saves. Revisit only if a second front end
  (Phase 8) needs other wording.
- **Splitting `model_edit.py` (544) and `model_remove.py` (541) by size.**
  About half of each is docstring and each has one reason to change; after
  app-core-02 `model_edit` shrinks anyway. No split.
- **`model_catalog.all_entries` against `launch_command.expand`** (both walk
  a base then its presets, `with_preset` per preset; third copy in
  `infrastructure/registry/yaml_registry.py:105-121`). Two copies in this
  area, three in the repo; they have different inputs (catalog vs one spec).
  Leave until a third in application appears; noted for the infrastructure
  reader.
- **`PullError`, `UiError`, `RuntimeCommandError`, `ModelEditError` as four
  exception classes.** They sit in different command modules and are caught
  by different entrypoints; merging adds coupling for no line saved.
- **Dependency hubs.** Fan-in (src and tests, import lines): `model_edit` 16,
  `doctor/check` 16, `ui` 10, `model_catalog` 4, `model_list` 4. Only
  `model_edit` is a hub with something unrelated in it (app-core-02);
  `doctor/check` is the framework and `ui` is a constants-plus-controller
  module, both fine. No cycles among the 27 files (every import inside the
  area goes from a use case to a leaf; checked with
  `git grep -n "^from crisol.application" -- <area>`). Outbound imports per
  module are at most 7 (`model_pull`).

## Duplication with other areas (named, not fixed)

- **Atomic replace aliases:** the type `Rewrite = Callable[[Path, str],
  object]` ("Replace a file with the text, atomically") is declared in
  `application/bench/results_csv.py:68`, `application/evals/results_csv.py:46`
  and `application/perf/perf_csv.py:61`: three copies, third occurrence
  reached. Owners: bench, evals and perf readers. Nothing in this area writes
  files (`safe_write.py` holds only type aliases).
- **CSV header and migration helpers** exist in `bench/results_csv.py`,
  `evals/results_csv.py` and `perf/perf_csv.py` (each with an "older headers,
  migrate atomically" path); not in this area.
- **`MIB`** also in `application/tuning/free_vram.py:19` and
  `application/tuning/run_one.py:59` (see app-core-03).
- **KV table** consumers in `application/tuning/free_vram.py` and
  `application/tuning/run_one.py` (see app-core-01).
- **Runtime id lookup** in `infrastructure/registry/yaml_registry.py:104`,
  `entrypoints/cli/bench_models.py:75` and `bootstrap.py:849` (see
  app-core-05).

## Used code that looks unused (checked, kept)

A script listed every `def`, `class` and constant in the area with one or
no reference in all of `src` (own file included); the only hit is
`ChatSession.reset` (app-core-08). All other names are used in their own
file or elsewhere. `copilot_instructions.INSTRUCTIONS` and
`doctor.deep_checks.*` are used in-module and by `entrypoints/cli/connect.py`
and `bootstrap.py`. No `slow`-only or doc-only path was found in this area.
