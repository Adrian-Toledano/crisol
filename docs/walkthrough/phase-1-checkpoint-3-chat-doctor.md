# Walkthrough: chat and doctor (Phase 1, checkpoint 3)

Plan commits 21-25: `72b9d9a` ChatSession, `755264e` streaming `chat`,
`168d08c` doctor Check framework, `fb1cdc8` residency checks, `b399a15`
doctor output and exit codes (plus `5f3ad91`, README diagrams). Then review
fixes and tests up to `9b03203` (`git log b399a15..HEAD`). After this you can
talk to a model from the terminal (`crisol chat`) and ask `crisol doctor`
whether the setup is healthy.

Nothing here was run against a real llama-swap, a real GPU or a real
`llama-swap.yaml` from a live install. See "Not verified" below.

## The big picture

Chat: `chat_command` builds a `ChatSession` from the container that
`bootstrap.build_container` returns.

```mermaid
flowchart LR
    chat["cli/chat.py<br/>chat_command"]
    session["ChatSession<br/>application/chat_session.py"]
    prov["LLMProvider"]
    reg["ModelRegistry"]

    chat --> session
    session --> prov
    session --> reg
```

Doctor: `run_checks` runs two groups of checks; the dashed arrows are the
two implementations of the new `ModelConfigSource` port.

```mermaid
flowchart LR
    doc["cli/doctor.py<br/>doctor_command"]
    runck["run_checks<br/>doctor/check.py"]
    c1["ServerReachableCheck<br/>DefaultModelCheck"]
    c2["TtlPolicyCheck<br/>MultipleRunningCheck<br/>OrphanedGpuProcessCheck"]
    p1["ModelRuntime<br/>ModelRegistry"]
    p2["ModelRuntime<br/>HardwareDetector<br/>ModelConfigSource (new)"]
    rdr["LlamaSwapConfigReader<br/>llamaswap/config_reader.py"]
    fcfg["FakeModelConfigSource"]

    doc --> runck
    runck --> c1
    runck --> c2
    c1 --> p1
    c2 --> p2
    p2 -.-> rdr
    p2 -.-> fcfg
```

Dotted means "implements". The CLI never builds an adapter: it calls
`build_container`, then hands each use case only the ports it needs.
`doctor` is a list of small `Check` objects; `chat` is one stateful
`ChatSession`.

## Reading order

1. [application/chat_session.py](../../src/crisol/application/chat_session.py):
   `ChatSession.send`, `stream`, `_request`, `_runtime_id`.
2. [entrypoints/cli/chat.py](../../src/crisol/entrypoints/cli/chat.py):
   `chat_command`, `open_session`, `converse`, `read_line`, `show_reply`,
   `format_footer`, `fail`.
3. [application/doctor/check.py](../../src/crisol/application/doctor/check.py):
   `Status`, `CheckResult`, `Check`, `run_checks`, `_run_safely`, `exit_code`.
4. [doctor/server_checks.py](../../src/crisol/application/doctor/server_checks.py):
   `ServerReachableCheck`, `DefaultModelCheck`.
5. [domain/ports.py](../../src/crisol/domain/ports.py): `ModelConfigSource`.
   [domain/models.py](../../src/crisol/domain/models.py): `ConfiguredModel`.
   [domain/errors.py](../../src/crisol/domain/errors.py): `ModelConfigError`.
6. [doctor/residency_checks.py](../../src/crisol/application/doctor/residency_checks.py):
   `TtlPolicyCheck`, `MultipleRunningCheck`, `OrphanedGpuProcessCheck`,
   `read_running`.
7. [llamaswap/config_reader.py](../../src/crisol/infrastructure/llamaswap/config_reader.py):
   `LlamaSwapConfigReader.models`, then `load_document`, `read_entries`,
   `build_model`, `read_seconds`, `to_ttl`. Fake:
   [fakes/model_config.py](../../src/crisol/infrastructure/fakes/model_config.py).
8. [entrypoints/cli/doctor.py](../../src/crisol/entrypoints/cli/doctor.py):
   `doctor_command`, `run_report`, `build_checks`, `report_to_dict`,
   `print_result`. Shared helpers in
   [cli/common.py](../../src/crisol/entrypoints/cli/common.py):
   `apply_provider`, `exit_with_error`.
9. [bootstrap/container.py](../../src/crisol/bootstrap/container.py) (a package since 0.9.0, ADR-0037): `Container`,
   `build_hardware`, `build_model_config_source`. Settings:
   `hardware`, `llama_swap_config` in
   [config/settings.py](../../src/crisol/config/settings.py).
10. `pyproject.toml`: the import-linter contract with `ignore_imports`.

Tests that specify behavior: `tests/unit/application/test_chat_session.py`,
`tests/unit/application/doctor/`, `tests/contracts/test_model_config_source.py`
(fake and real reader), `tests/unit/infrastructure/llamaswap/test_config_reader.py`,
`tests/unit/entrypoints/cli/test_chat.py` and `test_doctor.py`,
`tests/unit/architecture/test_layer_contracts.py`.

## Decisions worth understanding

- **History is recorded only on success.** `send` adds the user and reply
  messages after the provider returns. `stream` adds them only when the
  chunk with `done=True` arrives, so a failed or abandoned stream leaves the
  history unchanged.
- **Alias in, runtime id out.** `ChatSession._runtime_id` resolves an alias
  via the registry; `None` means the default for `ModelRole.CHAT`. The
  provider only ever sees runtime ids.
- **Errors become one line plus exit 1 at the CLI edge.** `fail` prints the
  message; for `ProviderUnavailable` it adds a hint to run `crisol doctor`.
  `exit_with_error` is `NoReturn`.
- **A check never stops the run.** `_run_safely` converts any exception in
  `Check.run` into a FAIL ("<name> crashed: <ExceptionType>", no hint, and
  no exception text, so nothing leaks).
- **Only FAIL sets exit code 1.** `exit_code` ignores WARN. WARN means
  "works, worth fixing".
- **"Skipped" is a WARN, not a PASS.** When the server cannot be asked,
  `DefaultModelCheck` and the residency checks return a WARN saying they
  were skipped (`read_running` returns `None`). The root cause is reported
  by `ServerReachableCheck`.
- **Unreadable config is a WARN.** `TtlPolicyCheck` turns `ModelConfigError`
  into a WARN, since the YAML may live elsewhere. A missing file does not
  break the doctor.
- **Each check gets only its ports,** never the container
  (`build_checks`). This is stated in the `Check` invariants.
- **Effective ttl is worked out in the adapter.** `ConfiguredModel.ttl` is
  already after llama-swap's rule: per-model `ttl` of -1 (the default)
  inherits `globalTTL`; 0 means never unload, which becomes `None`
  (`build_model`, `to_ttl`). The domain does not know the YAML rules.
  Bool values, negative `globalTTL`, `ttl` below -1, an empty `models` map
  and a too-large ttl (`OverflowError`) are all `ModelConfigError`.
- **The file is read on each `models()` call, not on construction,** so
  bootstrap can build the reader before the file exists and `doctor` reports
  it.
- **Orphan check looks at the first GPU only.** Crisol supports one GPU
  (see the class docstring). GPU held and nothing running gives a WARN with
  a restart hint.
- **Deviation from plan section 6 (user-approved).** The import-linter
  contract now has `ignore_imports = ["crisol.bootstrap ->
  crisol.infrastructure.**"]`, so entrypoints may import `bootstrap`, which
  imports infrastructure. Every other path from entrypoints to
  infrastructure stays forbidden. `unmatched_ignore_imports_alerting =
  "none"` stops the contract failing if that import ever disappears.
- **`doctor --json` prints only JSON** (`report_to_dict`: `ok` and a list
  of checks with lowercase status and `fix_hint` or null). Text output is
  rich (`print_result`).
- **New port, no ADR.** `ModelConfigSource` (Since 0.2) was added in this
  checkpoint. `TtlPolicyCheck` prints the hint "(ADR-0005)", but
  `docs/adr/` has no ADR-0005 (it has 0001, 0002, 0017, 0018, 0019), so
  that reference points at nothing.

## Not verified against a real server

- The ttl semantics (`globalTTL`, per-model `ttl` -1 and 0) come from reading
  the llama-swap v280 source, not from a live install.
- `tests/fixtures/llamaswap_config.yaml` is hand-built, not copied from a
  real deployment.
- The doctor has not run end to end against a real llama-swap plus a real
  nvidia-smi. Plan commit 18 (the first real-server check) is still open.
- Rich output was tested for text content; how it looks in a real terminal
  was not checked.

## Open questions

- `build_hardware` defaults to `"fake"` (sees no GPU), so the orphan check
  says "skipped: no GPU detected" until `hardware = "nvidia-smi"` is set.
- `llama_swap_config` is a relative path by default
  (`deploy/runtime/llama-swap.yaml`), so it depends on the working
  directory.

## Things to find in the code

- Which line in `ChatSession.stream` makes a half-read stream leave no
  trace in the history?
- What does `doctor` print for a check that raises `KeyError`, and does it
  still run the checks after it?
- A model has `ttl: 0` and `globalTTL: 300`. What `ConfiguredModel.ttl` does
  `build_model` produce, and what does `TtlPolicyCheck` say?
- Which check turns a `ModelConfigError` into a WARN, and where is the
  config path set?
- Why can `crisol.entrypoints` import `bootstrap` but not
  `infrastructure.llamaswap` directly? Find the setting in `pyproject.toml`
  and the test that proves it.
- Where does `crisol chat` suggest running `doctor`, and for which error?
- Which function decides the exit code, and which statuses count?
- With the fake settings, which `ConfiguredModel` does
  `build_model_config_source` return, and why does it have a ttl?
