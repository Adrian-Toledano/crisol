# Walkthrough: editor port, doctor editor checks, completion (Phase 5, checkpoint B)

Plan commits 89, 90, 80-83, 88 and 85 on branch `phase-5`, plus the review
fix batch and `623dd0b`. See them with `git log --oneline 265247a..phase-5`
(`265247a` is the last checkpoint A commit). Plan commit 84 was dropped.

After this, `connect continue` and `connect copilot` run through one port
(`EditorIntegration`), `crisol doctor` has an "Editor" group that reads
`/v1/models`, `doctor --deep` sends real requests, and TAB completes model
ids. Everything is tested with fakes and temp directories. Nothing was run
against a real editor session (see "Unverified").

## The big picture

```mermaid
flowchart LR
    port["domain/ports.py<br/>EditorIntegration"] -.-> ci["infrastructure/editors/continue_editor.py<br/>ContinueIntegration"]
    port -.-> cp["infrastructure/editors/copilot_editor.py<br/>CopilotIntegration"]
    boot["bootstrap.py<br/>build_editors"] --> ci
    boot --> cp
    boot --> ew["entrypoints/cli/editor_write.py"]
    ew --> port
    sm["infrastructure/llamaswap/served_models.py<br/>read_served_models"] --> boot
    dp["infrastructure/llamaswap/deep_probes.py<br/>run_deep_probes"] --> boot
    boot --> cont["Container.served_models, deep_probes"]
    cont --> doc["entrypoints/cli/doctor.py<br/>build_groups, run_report"]
    doc --> ec["application/doctor/editor_checks.py"]
    doc --> dc["application/doctor/deep_checks.py"]
    comp["entrypoints/cli/completion.py<br/>complete_model"] --> reg["bootstrap.build_registry"]
```

Layers touched: `domain` (the port, `MergeResult`, `ServedModel`,
`ProbeResult`, `ProbeOutcome`, `server_url` moved here from `application`),
`infrastructure` (editor adapters, `/v1/models` reader, deep probes, two
fakes), `application/doctor` (editor and deep checks), `entrypoints` (doctor,
completion, `editor_write`), `bootstrap.py` (wiring).

## Reading order

1. [ADR-0030](../adr/0030-editor-integration-port.md): why a port, the five
   operations, what was left out. Then the `EditorIntegration` class in
   [domain/ports.py](../../src/crisol/domain/ports.py) (invariants in its
   docstring) and `MergeResult`, `InvalidEditorConfig` in
   [domain/editors.py](../../src/crisol/domain/editors.py).
2. [continue_editor.py](../../src/crisol/infrastructure/editors/continue_editor.py)
   and [copilot_editor.py](../../src/crisol/infrastructure/editors/copilot_editor.py):
   `ContinueIntegration`, `CopilotIntegration`; then `bootstrap.build_editors`
   and [editor_write.py](../../src/crisol/entrypoints/cli/editor_write.py)
   (one write path for both).
3. `ServedModel`, `ProbeOutcome`, `ProbeResult` in
   [domain/models.py](../../src/crisol/domain/models.py).
4. [served_models.py](../../src/crisol/infrastructure/llamaswap/served_models.py):
   `read_served_models`, `fetch`, `parse_entries`, `to_served_model`,
   `read_capabilities`, `read_context_length`.
5. [editor_checks.py](../../src/crisol/application/doctor/editor_checks.py):
   `EditorEndpointCheck`, `EditorKeyCheck`, `ListedEntriesCheck` and its
   three children (`EditorModelsListedCheck`, `EditorToolCallingCheck`,
   `EditorContextCheck`), `is_below`.
6. [deep_probes.py](../../src/crisol/infrastructure/llamaswap/deep_probes.py):
   `run_deep_probes`, `probe_all`, `guarded`, then each `probe_*`. Then
   [deep_checks.py](../../src/crisol/application/doctor/deep_checks.py):
   `DeepRun`, `DeepProbeCheck`, `SkippedCheck`, `build_deep_checks`,
   `pick_target`.
7. [doctor.py](../../src/crisol/entrypoints/cli/doctor.py): `run_report`,
   `build_groups`, `GROUP_HEADINGS`, and the JSON builder (each check has
   `group`).
8. [completion.py](../../src/crisol/entrypoints/cli/completion.py):
   `complete_model`, `candidates`, `model_ids`, `preset_ids`.
9. [tests/conftest.py](../../tests/conftest.py) `sandbox_home` and
   `tests/unit/test_isolation.py`.

Tests, in the same order: `tests/contracts/test_editor_integration.py`
(over both adapters), `tests/unit/infrastructure/llamaswap/test_served_models.py`,
`tests/unit/application/doctor/test_editor_checks.py`,
`test_deep_probes.py` and `test_deep_probes_edges.py`, `tests/unit/test_bootstrap.py`.

## Decisions worth understanding

- **A port for editors (ADR-0030, commits 89/90).** Checkpoint A had two sets
  of free functions (render, locate, merge, check, write). Now both are
  adapters of one `Protocol`: `name`, `render`, `locate`, `merge`, `check`.
  A third editor adds one class, not two files. The first plan put the port in
  `application`; it moved to `domain/ports.py` (`2e42857`) with the other
  ports, so `domain` has no import from above. Commit 90 is the end-to-end
  tests on the real adapters (including a recorded VS Code file).
- **One `MergeResult`.** It replaces `ContinueMerge` and `CopilotMerge`
  (`text`, `added`, `skipped`, `replaced`, `dropped`, `changed`). Continue
  reports `dropped` as 0.
- **Idempotency is qualified.** Merging a result again with `replace` false
  adds nothing and says `changed` false. With `replace` true, Continue counts a
  replacement as a change (`efbfeef`). Read the port docstring.
- **Only `bootstrap` builds adapters.** `build_editors` returns a mapping by
  `name`; entrypoints pick one by key.
- **No port for the model list reader or the probes.** `ServedSource` is a
  `Callable[[], list[ServedModel]]` and `DeepProbes` a
  `Callable[[str, str], tuple[ProbeResult, ...]]`. CLAUDE.md: a port only when
  a phase first needs one; a plain function with a fake was enough. They are
  `None` for the fake runtime, and the checks then show `FAKE_SKIPPED`
  (one shared constant, `efcbd25`).
- **Doctor editor checks never load a model.** They read `GET /v1/models`
  only. They expect what `editor_entries` generates, presets included. A 401
  does not fail the endpoint check (the server answered); the key check
  reports it (`EditorKeyCheck`). A context window that the server advertises
  smaller than the configured one fails (`is_below`); not advertised is fine.
- **Entries that are not objects raise `ProviderError`** in `to_served_model`
  (`325346f`), not a raw `TypeError`.
- **`--deep` costs a model load.** It can swap the resident model, so the
  help and docs warn about it (`229463a`). It is off by default.
- **One run, five checks.** `DeepRun` calls the runner once, lazily;
  five `DeepProbeCheck` objects show one result each. The model loads once.
  `pick_target` prefers the first model that has a preset, so the preset-id
  probe has something to ask for.
- **Three outcomes.** `ProbeOutcome.UNSUPPORTED` maps to WARN, not FAIL:
  `/infill` or `/v1/completions` may just be unavailable (HTTP 400, 405,
  501; `NOT_SUPPORTED_STATUSES`). Streamed chat accepts SSE `data:` with or
  without a space (`2a6d12d`).
- **`guarded` makes every probe safe.** A probe that raises becomes a FAIL
  result instead of aborting the others. Timeouts: one default, 300 s read
  (a cold load is slow), 2 s connect.
- **The `group` field.** `run_report` returns `(group, name, result)` rows.
  The terminal prints a heading only for groups in `GROUP_HEADINGS`
  ("Editor"); the server group has none, so old output is unchanged. `--json`
  adds `group` to each check.
- **Tab completion never breaks the shell.** `complete_model` catches every
  exception and returns `[]`, because an error while pressing TAB would print
  a traceback into the prompt. With a colon it lists `<id>:<preset>`.
- **Test isolation (`623dd0b`).** Checkpoint A wrote default paths
  (`~/.continue/config.yaml`, VS Code's `User/` folder). A test that forgot to
  pass `--path` could read or overwrite the developer's real editor config.
  The autouse fixture `isolated_environment` now points `HOME`, `USERPROFILE`,
  `APPDATA`, `LOCALAPPDATA`, `XDG_DATA_HOME` and `XDG_CACHE_HOME` under
  `tmp_path` (not created). `test_isolation.py` checks that `Path.home()` and the
  default editor paths of both adapters on all three platforms stay under it.
- **Fakes cannot drift (`6100cfe`).** Tests in `test_bootstrap.py` and the
  fake tests check that the fake served-model list and fake probes use the
  same shapes as the real ones.
- **Review fix batch.** No new behaviour: Copilot check needs every model, and
  only empty ids count as placeholders (`1658253`); moved the unused
  `build_checks` out (`0c3833d`); one probe timeout default and stepdown order
  (`93151fb`); dropped the `ARG002` lint ignore (`42c1b30`); split end-to-end
  tests to one behaviour each (`fb9cb82`).
- **Commit 85, docs.** [docs/editor.md](../editor.md) (setup, roles, what
  loads a model, tab completion), README, `runtime.md`, CHANGELOG, version
  0.5.0. The tag is left to the user. Commit 84 (a capability key written to
  the llama-swap config) was dropped; the backlog says to check the key with
  `llama-swap -validate` first.

## Unverified

- The `/v1/models` fields `capabilities` and `context_length` as llama-swap
  really emits them, and whether the `function_calling` key is what it uses.
  The reader was written from the documented shape and tested with canned
  responses.
- All five deep probes against a real llama-swap and GPU: the tool-call
  request, `/infill` status codes and the preset id behaviour.
- A real Continue or Copilot session using the printed or written config (the
  manual editor session in the plan is still open).
- Tab completion in a real shell (bash, zsh, fish); tests call
  `complete_model` directly.

## Things to find in the code

- Which function in `domain/ports.py` names the two methods that raise
  `InvalidEditorConfig`, and why does `check` raise in more cases than
  `merge`?
- Where is the adapter chosen by name for `connect --write`, and what builds
  the mapping?
- Why is `ServedSource` a `Callable` and not a port? Which file says so?
- What does `EditorKeyCheck` do on a 401, and what does
  `EditorEndpointCheck` do on the same 401?
- Why are the three listed checks children of one class? What do they share
  (`ListedEntriesCheck`)?
- How does `DeepRun` make sure the model is loaded only once for five
  checks?
- Which status codes make a probe UNSUPPORTED (WARN) instead of FAIL?
- What does `pick_target` return for an empty registry, and which check
  shows that?
- Where does the `group` field enter the report, and why does the server
  group print no heading?
- What happens in `complete_model` if the registry file is broken?
- Which test proves a test cannot reach the real home, and which function in
  `conftest.py` sets the variables? Why is `APPDATA` in the list?
- Which test stops a fake from drifting from its real counterpart?
