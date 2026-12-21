# Infrastructure and fakes findings

Scope: `src/crisol/infrastructure/**` except `infrastructure/perf`
(compose, editors, fakes, files, gguf, hardware, llamaswap, modelstore,
openai_compat, registry, sensors). Read by hand, whole area, 8,229 lines in
45 files. Method: [../phase-9-method.md](../phase-9-method.md).

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| infra-01 | The two model stores repeat `files()`, `remove()`, token masking and the timeout | 9 | no | low | S | refactor(modelstore): share the store code of the two adapters |
| infra-02 | A safe_write test patches `mode_of`, which blocks merging the temp-file code | 4 | no | low | S | test(files): make the chmod failure through `Path.chmod` |
| infra-03 | `write_temp` and `mode_of` exist twice in `files/` | 9 | no | medium | S | refactor(files): one temp-file writer for both atomic writers |
| infra-04 | Transport-error mapping is written three times in `llamaswap/`, and `runtime.py` is a hub for helpers | 8, 9 | no | low | S | refactor(llamaswap): one error mapper and one HTTP helper module |
| infra-05 | "Use the given client or open my own" is written four times | 9 | no | low | S | refactor(infra): one context manager for the optional HTTP client |
| infra-06 | `is_count` is defined twice in `openai_compat/` | 9 | no | low | S | refactor(openai_compat): one `is_count` |
| infra-07 | `THROTTLE_COLUMN` is never read | 6 | no | low | S | refactor(sensors): drop the unused THROTTLE_COLUMN |
| infra-08 | The YAML read-and-wrap block exists in five modules (two here) | 9 | no | medium | M | cross-area, owner to decide; see the finding |

Counts: 8 findings, 0 high, 2 medium (infra-03, infra-08), 6 low.

Top five by value over cost: infra-01, infra-04, infra-03 (after infra-02),
infra-05, infra-06.

Churn context: this area changes little. The most touched files are
`openai_compat/_wire.py` (9 commits) and the three `registry/` modules (6
each). Every file named below has 2 to 5 commits, so the value of each
finding is the lines and the number of copies kept in step, not churn.
No `design.csv` figure is quoted: none was read for this area.

Checked and not findings, with the reason, are at the end of the file.

---

### infra-01: The two model stores repeat `files()`, `remove()`, token masking and the timeout

- **Rule or principle:** 9 (do not repeat code; the copies must always
  change together), 8 (internal dependencies).
- **Where:**
  [http_store.py:111-124](../../../src/crisol/infrastructure/modelstore/http_store.py#L111-L124),
  [hub_store.py:123-138](../../../src/crisol/infrastructure/modelstore/hub_store.py#L123-L138)
  (`files`);
  [http_store.py:190-206](../../../src/crisol/infrastructure/modelstore/http_store.py#L190-L206),
  [hub_store.py:209-225](../../../src/crisol/infrastructure/modelstore/hub_store.py#L209-L225)
  (`remove`);
  [http_store.py:297-311](../../../src/crisol/infrastructure/modelstore/http_store.py#L297-L311),
  [hub_store.py:308-320](../../../src/crisol/infrastructure/modelstore/hub_store.py#L308-L320)
  (masking);
  [http_store.py:105](../../../src/crisol/infrastructure/modelstore/http_store.py#L105),
  [hub_store.py:120](../../../src/crisol/infrastructure/modelstore/hub_store.py#L120)
  (timeout).
- **What is wrong:** both adapters list files with the same body
  (`sorted(self.directory.glob(f"*{MODEL_SUFFIX}"))`, then the
  `is_file()` and not-hidden filter) and delete them with the same body
  (`listed = {file.name for file in self.files()}` then `unlink`). Both
  mask the token with the same two lines
  (`text = f"{type(error).__name__}: {error}"` then
  `text.replace(token, "***")`); only the sentence around it differs
  ("cannot reach the hub" and "the hub failed"). Both build
  `httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))`. `hub_store`
  already imports eight names from `http_store` (`MODEL_SUFFIX`,
  `auth_headers`, `done_progress`, `is_complete`, `raise_for_status`,
  `read_prefix`, `verify`, `verify_part`), so the two files are coupled
  anyway, through a module that is also the HTTP adapter.
- **Cost of keeping:** a change to what counts as a model file (for
  example a new suffix, or skipping a symlink) must be made in both
  adapters and the contract test only proves it for the cases it lists. A
  token-masking fix (a security rule) must be made twice.
- **Benefit of changing:** about 40 lines out of 1,043. One home for the
  disk-side rules (`list_model_files(directory)`,
  `remove_model_file(directory, name)`, `mask_token(token, text)`, the
  timeout constant) in a new `modelstore/_shared.py`, plus the eight
  helpers `hub_store` borrows (`verify`, `verify_part`, `is_complete`,
  `done_progress`, `read_prefix`, `auth_headers`, `raise_for_status`),
  which then leave `http_store.py` at about 460 lines and make it only the
  HTTP adapter. `hub_store` then imports `_shared`, not a sibling adapter.
- **Churn:** `http_store.py` 3 commits, `hub_store.py` 3 commits.
- **Proof:** sameness, shown side by side. `files`: http_store.py:111-124
  and hub_store.py:123-138 differ only in the docstring (hub says "the
  library's hidden `.cache` folder"). `remove`: the two bodies, with the
  docstring field lines removed, are byte-identical (checked with `diff`,
  no output). Masking: http_store.py:297-311 and hub_store.py:308-320 are
  the same five lines. `git grep -n '"\*\*\*"' -- src` gives exactly these
  two hits. Timeout: `git grep -n "httpx.Timeout(60.0, connect=10.0)" -- src`
  gives http_store.py:105 and hub_store.py:120.
- **Public surface:** no.
- **Risk:** low. Both stores run the one contract test
  (`tests/contracts/test_model_store.py`) and each has a unit file
  (`tests/unit/infrastructure/modelstore/`); the code stays in the same
  package and keeps its names, so the tests are untouched.
- **Proposed commit:** `refactor(modelstore): share the store code of the
  two adapters` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-02: A safe_write test patches `mode_of`, which blocks merging the temp-file code

- **Rule or principle:** 4 (code or tests, never both in one commit; a
  refactor must pass the existing tests untouched), 9.
- **Where:**
  [test_safe_write.py:549-559](../../../tests/unit/infrastructure/files/test_safe_write.py#L549-L559)
  (the test), [safe_write.py:176-195](../../../src/crisol/infrastructure/files/safe_write.py#L176-L195)
  (`mode_of` call site).
- **What is wrong:** the test does
  `monkeypatch.setattr(module, "mode_of", vanish_and_fail)`, so it relies
  on `safe_write.write_temp` looking up the module-level name `mode_of`.
  If infra-03 moves `write_temp` and `mode_of` into a shared module, the
  patch no longer reaches the call and the test fails or passes for the
  wrong reason. The same file patches `backup_stamp` (lines 86, 110) and
  `ensure_unchanged` (line 581); those two stay in `safe_write.py` and are
  not affected.
- **Cost of keeping:** infra-03 cannot be a code-only commit that leaves
  the tests untouched.
- **Benefit of changing:** the seam becomes the real failing call
  (`Path.chmod` raising `OSError("chmod failed")`), which tests the same
  behavior (the temp file is removed and the original `OSError` surfaces)
  without naming an internal function. The tests-only commit leaves
  `src/` byte-identical; the old and the new test both pass on it.
- **Churn:** `test_safe_write.py` was not counted; `safe_write.py` has 1
  commit.
- **Proof:** `git grep -n "mode_of\|write_temp\|NEW_FILE_MODE\|DEFAULT_MODE" -- tests`
  gives one hit that targets the function, test_safe_write.py:557 (the
  other hits are `CRISOL_DEFAULT_MODEL` strings, not this name).
  `git grep -n "monkeypatch.setattr(module" -- tests/unit/infrastructure/files`
  lists the four patches above.
- **Public surface:** no.
- **Risk:** low. One test changes and its mutation survivors for
  `files/safe_write.py` must not grow (`make mutate FILES=...`). The
  removed form names its replacement: the same test, with the failure
  injected one level lower.
- **Proposed commit:** `test(files): make the chmod failure through
  Path.chmod` (tests-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none (and it comes before infra-03).

### infra-03: `write_temp` and `mode_of` exist twice in `files/`

- **Rule or principle:** 9 (the copies must always change together: they
  carry the fsync and permission rules of every atomic write), 5.
- **Where:**
  [atomic_write.py:56-92](../../../src/crisol/infrastructure/files/atomic_write.py#L56-L92)
  and
  [safe_write.py:176-216](../../../src/crisol/infrastructure/files/safe_write.py#L176-L216).
- **What is wrong:** `write_temp(target, data: bytes)` in atomic_write and
  `write_temp(real, text: str)` in safe_write both do
  `tempfile.mkstemp(dir=parent, prefix=f".{name}.", suffix=".tmp")`, write,
  `flush()`, `os.fsync(...)`, `temp.chmod(mode_of(target))`, and on any
  `BaseException` unlink the temp and re-raise. `mode_of` is the same
  seven lines with a different name for the default constant
  (`DEFAULT_MODE` and `NEW_FILE_MODE`, both `0o644`). The only difference:
  safe_write opens the stream in text mode with `encoding="utf-8",
  newline=""`, atomic_write in binary mode.
- **Cost of keeping:** any change to the durability rules (for example
  fsync of the directory, or a different default mode) has to be made in
  two places, and only one of them (`write_if_changed`) feeds
  `llamaswap/validate.py`. About 30 duplicated lines.
- **Benefit of changing:** `safe_write` calls
  `atomic_write.write_temp(real, text.encode("utf-8"))` and loses its own
  copy and `mode_of` (about 30 lines out of 390 in the two files); the
  text-mode and byte-mode outputs are the same bytes, because
  `newline=""` writes `\n` unchanged and the text is encoded as UTF-8.
- **Churn:** `atomic_write.py` and `safe_write.py` 1 commit each (not in
  the top list); the behavior they guard (ADR-0024) is one of the
  project's safety rules.
- **Proof:** sameness, side by side: atomic_write.py:56-82 and
  safe_write.py:176-202 (`write_temp`), atomic_write.py:85-98 and
  safe_write.py:205-216 (`mode_of`). Callers:
  `git grep -n "write_temp\|mode_of" -- src` gives atomic_write.py (def and
  use), safe_write.py (def and use) and validate.py:125 (imports
  `atomic_write.write_temp`). A third atomic-looking write is
  `perf/system.py:99-100` (fixed temp name, no fsync, no mode); it is in
  the perf area, named here and not proposed for merging.
- **Public surface:** no.
- **Risk:** medium: the code protects the user's editor config and the
  llama-swap config, and the unit file has 37 tests, but one of them
  patches `mode_of` (see infra-02); do infra-02 first.
- **Proposed commit:** `refactor(files): one temp-file writer for both
  atomic writers` (code-only; the existing tests pass untouched after
  infra-02).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** infra-02.

### infra-04: Transport-error mapping is written three times in `llamaswap/`, and `runtime.py` is a hub for helpers

- **Rule or principle:** 9 (third occurrence), 8 (fan-in: `llamaswap/runtime.py`
  is imported by three sibling modules for helpers, not for the runtime).
- **Where:**
  [runtime.py:166-176](../../../src/crisol/infrastructure/llamaswap/runtime.py#L166-L176),
  [served_models.py:72-79](../../../src/crisol/infrastructure/llamaswap/served_models.py#L72-L79),
  [deep_probes.py:121-128](../../../src/crisol/infrastructure/llamaswap/deep_probes.py#L121-L128).
  Related: [runtime.py:210-232](../../../src/crisol/infrastructure/llamaswap/runtime.py#L210-L232)
  and [_errors.py:30-66](../../../src/crisol/infrastructure/openai_compat/_errors.py#L30-L66).
- **What is wrong:** three modules map an httpx failure with the same
  chain: `except httpx.TransportError` becomes "cannot reach llama-swap:
  {error}", `except (httpx.HTTPError, httpx.InvalidURL)` becomes "HTTP
  error: {error}". Runtime and served_models raise `ProviderUnavailable`
  and `ProviderError`; deep_probes returns the same two strings in a
  failing `ProbeResult`. `served_models`, `server_state` and
  `deep_probes` import `LIST_TIMEOUT`, `API_SUFFIX`, `server_root`,
  `error_from_response`, `read_list` and `read_text` from `runtime.py`
  (fan-in 4 on `runtime`, the highest in the area), so a change to the
  class module is a change to the helpers all three use.
  `openai_compat/_errors.py` has a function with the same name,
  `error_from_response`, and the same `(502, 503, 504)` rule, but with
  different messages and statuses (404, 422, context overflow); those
  two stay separate on purpose: merging them would couple the two adapters.
- **Cost of keeping:** a new llama-swap status or message must be added in
  three or four places; a reader must learn two functions with the same
  name.
- **Benefit of changing:** a `llamaswap/_http.py` with `server_root`,
  `API_SUFFIX`, the timeouts, `error_from_response`, `read_list`,
  `read_text` and `translate_transport_error(error) -> tuple[bool, str]`
  (or two small functions). About 15 lines less and fan-in on `runtime.py`
  drops from 4 to 1. `openai_compat` is not touched.
- **Churn:** `runtime.py` 4 commits, `served_models.py` 3, `deep_probes.py` 3.
- **Proof:** sameness, by file:line: runtime.py:168-176, served_models.py:74-79,
  deep_probes.py:123-128. `git grep -n "cannot reach llama-swap" -- src`
  gives exactly these three hits;
  `git grep -n "HTTP error" -- src` gives runtime.py:176, served_models.py:79,
  deep_probes.py:128 and openai_compat/provider.py:198 (a fourth, with
  other wording). `git grep -n "502" -- src` gives runtime.py:227 and
  _errors.py:61.
- **Public surface:** no (messages are text of errors; tests compare them,
  so the strings must stay byte-identical, and they do).
- **Risk:** low: `tests/unit/infrastructure/llamaswap/` and the runtime
  contract cover all three.
- **Proposed commit:** `refactor(llamaswap): one error mapper and one HTTP
  helper module` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** infra-05 (do it in the same module).

### infra-05: "Use the given client or open my own" is written four times

- **Rule or principle:** 9 (third occurrence).
- **Where:**
  [served_models.py:53-58](../../../src/crisol/infrastructure/llamaswap/served_models.py#L53-L58),
  [server_state.py:60-65](../../../src/crisol/infrastructure/llamaswap/server_state.py#L60-L65),
  [deep_probes.py:57-66](../../../src/crisol/infrastructure/llamaswap/deep_probes.py#L57-L66),
  [compose/probes.py:26-32](../../../src/crisol/infrastructure/compose/probes.py#L26-L32).
- **What is wrong:** each public function ends with
  `if client is not None: return f(client, ...)` and
  `with httpx.Client(trust_env=False) as own_client: return f(own_client, ...)`.
  The body is written twice per module, once for each client, to avoid a
  context manager for the "given" case.
- **Cost of keeping:** a change to how the own client is built (a
  timeout, `trust_env`, a transport) is made in four places; each function
  shows its call twice, which makes `run_deep_probes` six lines of
  plumbing.
- **Benefit of changing:** one `optional_client(client, **options)`
  context manager (a `contextlib.contextmanager` that yields the given
  client untouched or a new one and closes only the new one) leaves one
  call per function. About 12 lines less. It is the same helper infra-04
  needs (put it in `llamaswap/_http.py`; `compose/probes.py` would then
  import from `llamaswap`, so put it in a neutral
  `infrastructure/http_client.py` instead, 20 lines, 4 importers; that is
  the choice the coder makes at the time).
- **Churn:** the four files have 3, 3, 3 and 2 commits.
- **Proof:** sameness: the four `trust_env=False` hits of
  `git grep -n "trust_env" -- src` outside `runtime.py` and `provider.py`
  (those two build a default client in `__init__`, which is a different
  case) are served_models.py:56, server_state.py:63, deep_probes.py:62,
  probes.py:30; each sits behind `if client is not None`.
- **Public surface:** no.
- **Risk:** low: each module has unit tests that inject a mock-transport
  client (see `tests/unit/infrastructure/llamaswap/` and `compose/`).
- **Proposed commit:** `refactor(infra): one context manager for the
  optional HTTP client` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-06: `is_count` is defined twice in `openai_compat/`

- **Rule or principle:** 9 (the copies must change together: it is a rule
  about what a JSON number is).
- **Where:**
  [_errors.py:97-105](../../../src/crisol/infrastructure/openai_compat/_errors.py#L97-L105),
  [_wire.py:302-311](../../../src/crisol/infrastructure/openai_compat/_wire.py#L302-L311).
- **What is wrong:** the same function, name and body
  (`isinstance(value, int) and not isinstance(value, bool)`, both
  `TypeGuard[int]`), written in two modules of one package.
  `_stream.py:19` already imports it from `_wire`.
- **Cost of keeping:** two copies of a small rule; a reader has to check
  that they match.
- **Benefit of changing:** `_errors.py` imports it from `_wire.py` (no
  cycle: `_wire` imports only the domain), about 10 lines less.
- **Churn:** `_wire.py` 9 commits, `_errors.py` 5.
- **Proof:** `git grep -n "def is_count" -- src` gives exactly these two.
  The same "an int that is not a bool" test is written inline seven more
  times in this area with a different bound each: runtime.py:270,
  served_models.py:146, server_state.py:128, config_reader.py:237,
  registry/fields.py:69, yaml_registry.py:373 and `is_number` at
  _wire.py:382 (a float variant), and four more outside it
  (`config/bench_cases.py:77`, `config/experiment_file.py:153` and
  `:167`, `application/evals/ifeval_checks.py:122`). Those differ by a bound
  or a message, so they are not merged here; if a shared helper is wanted
  across areas, it is a decision for the coordinator.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor(openai_compat): one is_count` (code-only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-07: `THROTTLE_COLUMN` is never read

- **Rule or principle:** 6 (code that no use path reaches).
- **Where:**
  [nvidia_smi_sensor.py:36](../../../src/crisol/infrastructure/sensors/nvidia_smi_sensor.py#L36).
- **What is wrong:** `THROTTLE_COLUMN = 6` is defined and never used;
  `reading_from_row` unpacks the nine columns by position instead.
- **Cost of keeping:** one line that suggests an index is used somewhere.
- **Benefit of changing:** one line less; no behavior change.
- **Churn:** the file has 1 commit.
- **Proof:** a word count of every identifier over `src` and `tests`
  (`git grep -h -o -w -E '[A-Za-z_][A-Za-z_0-9]*' -- src tests`) gives
  this name once, at its definition. `git grep -n "THROTTLE_COLUMN" -- .`
  (the whole repo, docs, config and Makefile included) gives the same
  single line. It is also not a string key. It was the only top-level name
  in the area with a single occurrence.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `refactor(sensors): drop the unused
  THROTTLE_COLUMN` (code-only; can ride along with any other commit that
  touches the file only if the coordinator accepts two behaviors in one
  commit, which rule 4 does not, so keep it alone).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### infra-08: The YAML read-and-wrap block exists in five modules (two here)

- **Rule or principle:** 9 (third occurrence), cross-area: named here,
  not fixed here.
- **Where:**
  [config_reader.py:85-93](../../../src/crisol/infrastructure/llamaswap/config_reader.py#L85-L93),
  [yaml_registry.py:243-251](../../../src/crisol/infrastructure/registry/yaml_registry.py#L243-L251);
  outside this area: `config/bench_cases.py:45-51`,
  `config/settings.py:220-224` (`read_yaml_mapping`),
  `config/experiment_file.py:252-255`.
- **What is wrong:** each module does
  `yaml.safe_load(path.read_text(encoding="utf-8"))` inside
  `except (OSError, UnicodeDecodeError)` ("cannot read") and
  `except yaml.YAMLError` ("invalid YAML"), then maps to its own error
  class (`ModelConfigError` in config_reader, `ConfigError` in the other
  four). `config_reader.load_document` and `settings.read_yaml_mapping`
  also repeat the "None is `{}`, a non-mapping is an error" tail.
- **Cost of keeping:** the wording of a read error (which the user sees in
  `doctor` and `model` commands) changes in five places. Five copies is
  past the third-occurrence threshold.
- **Benefit of changing:** one reader returning the document or raising a
  neutral exception that each caller maps; about 30 lines less. The owner
  is not infrastructure: `config/` cannot import `infrastructure/`, and
  infrastructure importing `config/` crosses the layer rule the other way,
  so the shared helper has to live in a neutral place; that is a layer
  question and the coordinator decides.
- **Churn:** `config_reader.py` 4 commits, `yaml_registry.py` 6.
- **Proof:** `git grep -n "yaml.safe_load" -- src` gives seven lines;
  five of them are this exact try block (the list above); the other two are
  `continue_editor.py:317` (different, maps to `InvalidEditorConfig`) and
  `:352` (re-reads text the module produced). The error text is public
  output of the CLI; `grep -n "invalid YAML" -- src` gives config_reader.py:90,
  yaml_registry.py:248, bench_cases.py:50, settings.py:223 and
  experiment_file.py:255.
- **Public surface:** no for the code, but error messages reach the user
  (not a command, option, header or setting); they must stay
  byte-identical.
- **Risk:** medium: five callers in three layers, and a layer decision.
- **Proposed commit:** none from this reader; hand to the reader of
  `config/` and the coordinator.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** a coordinator decision on where a shared reader may live.

---

## Checked and not findings

Each line is a thing that looked like a candidate, with the proof and the
reason it is closed.

- **Unused fakes.** Closed, none unused. All 13 fakes are used.
  `git grep -l "<Name>" -- tests` gave 8 to 21 test files each for
  `FakeGpuSensor`, `FakeHardware`, `FakeLLMProvider`,
  `FakeModelConfigSource`, `InMemoryRegistry`, `FakeRuntime` and
  `FakeModelStore`, plus 3 for `FakeDeepProbes`, 4 for `FakeServedModels`,
  2 each for `RecordingOpener`, `RecordingProbe` and `RecordingRunner`, and
  1 for `fake_pinned_tags` (test_doctor.py:41, :102). `bootstrap.py` uses
  seven of them (the `--provider fake` and demo paths).
- **Unused fake options.** Closed, none unused. Every constructor argument
  has a caller in `tests/` or `bootstrap.py`: `detail=` (test_deep_checks.py:112),
  `chunk_size=` (test_fake_llm_provider.py:97, :193), `reasoning=`,
  `fingerprint=`, `tool_calls=`, `finish_reason=` (test_runner.py:312),
  `default_reply=`, `replies=`, `unavailable=`, `known_models=`,
  `unauthorized=` (3 uses), `readable=` (6 uses), `docker_missing=` (2),
  `exit_code=` (2), `succeeds=` (test_ui.py:113), `chunk_bytes=` (6),
  `reachable=` (35), `seed_corrupt` (21), `seed_remote` (24).
- **`ModelStore.remove` has no caller.** Wrong at first sight, closed:
  `bootstrap.py:490` passes `store.remove` as `remove_file` to
  `RemoveTools`, and `application/model_remove.py:483-502` calls it.
- **`close()` of `LlamaSwapRuntime` and `OpenAICompatProvider`** is never
  called from `src/`; only `tests/contracts/live_server.py` (slow tests)
  calls it. Kept: it is the only way a live test or a long-running host
  closes the client, a few lines each, and a closing method on an adapter
  that owns a client is not a taste item. Decision for the user if the
  server (ADR-0022) stays deferred.
- **`http_store.py` (595 lines) and `hub_store.py` (448).** A split by
  size alone is rejected: 290 and 213 of those lines are docstrings, the
  files change 3 times in total, and the functions are in stepdown order
  and under 30 lines each. The real cost is the sharing in infra-01, not
  the length.
- **Other long files** (`gguf/reader.py` 552, `copilot_editor.py` 495,
  `_wire.py` 430, `yaml_writer.py` 395): the longest function body is 29
  lines (`registry/yaml_registry.py:build_spec`), 27
  (`_stream.py:chunks_from_data`), 26 (`continue_editor.py:merge_continue_config`)
  and 22 (`_errors.py:error_from_response`, `gguf/reader.py:build_header`).
  Nothing is over the limit I would call a readability problem; closed.
- **Editor merge loops.** `continue_editor.merge_continue_config`
  (add, skip or replace by name) and `copilot_editor.merge_model` do the
  same three-way step on different formats, and `find_position`
  (continue_editor.py:355), `find_model` (copilot_editor.py:414) and
  `find_group` (copilot_editor.py:323) are the same "index of the first
  match" loop. That is two copies of the merge and three small search
  loops with different keys; a second copy alone does not justify an
  abstraction. Closed until a third editor exists.
- **Atomic writes in editors and registry.** The editors and
  `registry/yaml_writer.py` do not write files: they return text, and
  `files/safe_write.py` writes it, so the only duplicated atomic code is
  infra-03. `application/tuning/confirm_store.py:64` (`write_text`, not
  atomic) and `perf/system.py:99` are outside this area.
- **CSV and YAML readers.** In this area only `hardware/nvidia_smi.py`
  reads CSV (`parse_rows`, one use, shared with the sensor). The CSV
  header-as-schema code is in `application/` (bench, evals, tuning, perf),
  which is another reader's area. The YAML readers are infra-08.
- **`sensors/nvidia_smi_sensor.py` imports `parse_rows` and `run_command`
  from `hardware/nvidia_smi.py`** and repeats the `Runner` alias. Two
  adapters of two ports sharing one command wrapper is a sibling import,
  not a cycle; fan-in 2, one import each. Left alone: a third file for
  three lines costs more than it gives. The same `subprocess.run` shape
  also appears in `compose/commands.py:38` and `perf/system.py:117` with
  different flags (`check=True` against `check=False`).
- **Fan-in and fan-out (counted from `ast`, `infrastructure` only, `perf`
  excluded).** Highest fan-out: `fakes/__init__` 7 (it is the re-export
  list), `openai_compat/provider` 6, `registry/yaml_registry` 5. Highest
  fan-in: `llamaswap/runtime` 4 (see infra-04), then 2 for
  `atomic_write`, `nvidia_smi`, `deep_probes`, `http_store`,
  `yaml_registry`, `_wire` and `exec_result`. No cycle was found in this
  area, no module is imported by more than four others, so no hub other
  than `llamaswap/runtime`.
- **Boundaries.** Every adapter imports only `crisol.domain` and its own
  package or a sibling infrastructure module. `huggingface_hub` is
  imported only in `hub_store.py` (also enforced by import-linter,
  pyproject.toml:154). No `application/` or CLI wording in
  infrastructure. Closed.
- **Fakes shipped in `src/`.** `RecordingRunner`, `RecordingOpener`,
  `RecordingProbe` and `fake_pinned_tags` are used only by tests, and
  three fakes (`FakeDeepProbes`, `FakeModelStore`, `FakeServedModels`) are
  not in `fakes/__init__.py`'s `__all__`. The plan puts fakes in `src/`
  (CLAUDE.md), and the cost is under 150 lines; closed, not changed.
- **Phase 8 and the server.** Nothing in this area refers to deferred
  work (`git grep -n -i "reflection\|LoopStage\|CodeSandbox\|RunStore" -- src/crisol/infrastructure`
  gives no hits).
