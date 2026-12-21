# Walkthrough: runtime commands, reload and doctor (Phase 4, checkpoint B2)

Plan commits 69-73 plus follow-ups, from `e232a3b` to `5eda3fc`. See them
with `git log --oneline e232a3b..HEAD`. The ADRs touched are 0024 (the
rename trap and the compose mount) and 0028; no new ADR. Release prep for
v0.4.0 is `e57c9d6`.

Checkpoint B1 gave `crisol model add|set|remove` and the stores. This
checkpoint does three things around them. It splits editing `models.yaml`
from applying it to llama-swap (`model apply`). It adds `crisol runtime
status|unload`. It adds two `doctor` WARN checks about model files. A few
small fixes (`crisol ui start`, the MoE placeholder, `model list` order) came
along. Everything is tested with fakes. Real llama-swap and Docker are **not
verified** except by one `slow` test (see the last section).

## The big picture

Editing and applying: `add`, `set` and `remove` write `models.yaml`; only
`apply` writes `llama-swap.yaml`, which llama-swap reloads from the mounted
folder.

```mermaid
flowchart LR
    cm["cli/model.py<br/>add set remove, apply, list"]
    edit["application/model_edit.py<br/>run_edit (models.yaml only)"]
    app["application/model_apply.py<br/>run_apply, config_state"]
    yml["models.yaml"]
    cfg["llama-swap.yaml"]
    rt["llama-swap<br/>(reloads on file change)"]

    cm --> edit --> yml
    cm --> app --> cfg
    cfg -. "directory mount, rename write" .-> rt
```

The other three commands, each with its use case.

```mermaid
flowchart LR
    cr["cli/runtime.py<br/>status, unload"]
    ctl["application/runtime_control.py<br/>run_status, run_unload"]
    rt["ModelRuntime<br/>(llama-swap)"]
    cd["cli/doctor.py"]
    chk["doctor/model_checks.py<br/>ModelFilesCheck, ModelsFolderCheck"]
    res["doctor/residency_checks.py"]
    cu["cli/ui.py"]
    ui["application/ui.py<br/>UiController.up"]
    dock["compose/commands.py"]

    cr --> ctl --> rt
    cd --> chk
    cd --> res
    cu --> ui --> dock
```

The commands hold no logic: they call a `run_*` function and turn errors
into exit code 1. `bootstrap.py` builds the tools (`build_apply_tools`,
`build_runtime_tools`, `build_compose_env`).

## Reading order

1. [application/model_edit.py](../../src/crisol/application/model_edit.py)
   `run_edit` (now writes only `models.yaml`) and `reload_hint`.
2. [application/model_apply.py](../../src/crisol/application/model_apply.py)
   `run_apply`, `agree_to_unload`, `unload_question`, `config_state`,
   `render_config_state`. Then `apply_command` in
   [entrypoints/cli/model.py](../../src/crisol/entrypoints/cli/model.py).
3. [deploy/runtime/compose.yaml](../../deploy/runtime/compose.yaml): the
   `./:/app/cfg:ro` mount and `--config /app/cfg/llama-swap.yaml`. Then
   [tests/integration/test_live_config_reload.py](../../tests/integration/test_live_config_reload.py)
   (`box`, `wait_for_reload`, `test_a_rename_write_is_seen_and_reloaded`).
4. [application/runtime_control.py](../../src/crisol/application/runtime_control.py)
   `run_status`, `model_line`, `run_unload`, `unload_all`, then
   [entrypoints/cli/runtime.py](../../src/crisol/entrypoints/cli/runtime.py)
   `status_command`, `unload_command`.
5. [application/doctor/model_checks.py](../../src/crisol/application/doctor/model_checks.py)
   `ModelFilesCheck`, `scan_files`, `describe_scan`, `fix_clause`, then
   `ModelsFolderCheck` and `normalize`. Wiring: `build_compose_env` in
   [bootstrap/doctor_sources.py](../../src/crisol/bootstrap/doctor_sources.py) (a package since 0.9.0, ADR-0037).
6. [application/doctor/residency_checks.py](../../src/crisol/application/doctor/residency_checks.py):
   the orphaned GPU process hint (now names `crisol runtime unload --all`).
7. Small ones: `default_first` in
   [application/model_list.py](../../src/crisol/application/model_list.py);
   `UiController.up` and `_require_own_service` in
   [application/ui.py](../../src/crisol/application/ui.py);
   [docs/examples/models-moe.yaml](../../docs/examples/models-moe.yaml).

Tests: `tests/unit/application/test_model_apply.py`,
`test_runtime_control.py`, `doctor/test_model_checks.py`, `test_ui.py`;
`tests/unit/entrypoints/cli/test_model_apply.py`, `test_runtime.py`,
`test_model_list_config.py`, `test_doctor.py`, `test_ui.py`;
`tests/unit/deploy/test_runtime_files.py`.

## Decisions worth understanding

- **The rename trap (ADR-0024, `78a4035`).** Crisol writes the config with
  a temp file and a rename, so the host path gets a new inode. A single-file
  bind mount keeps pointing at the old inode, so llama-swap's watcher never
  sees the change. Compose therefore mounts the whole `deploy/runtime`
  folder read-only at `/app/cfg`. Cost: `.env` and `compose.yaml` are visible
  inside the container, so keep secrets out of that folder. A `slow` test
  starts its own container and proves a rename write is seen. It is skipped
  by `make check` and CI.
- **Edit versus apply (`13a345e`, `59967b4`).** Any write to
  `llama-swap.yaml` makes llama-swap reload and unload the running model.
  So `add|set|remove` change only `models.yaml`. `model apply` generates the
  config, writes it only if it changed, and asks first when a model is
  running (`-y` skips the question). With `runtime: fake` it never asks.
- **`model list` reports drift (`fb774c8`).** `config_state` only reads: it
  compares generated text with the file on disk (`MISSING`, `UP_TO_DATE`,
  `OUT_OF_DATE`). It never calls the runtime.
- **Reload hint replaces the recreate hint.** After the mount change the
  message says llama-swap reloads in about 2 seconds and unloads the running
  model (`reload_hint`). The "recreate the container" advice is gone.
- **The idle ttl is the configured one.** `runtime status` prints per model
  `id: state, unloads after N s idle` or `never unloads` (`model_line`). The
  runtime reports the configured ttl, not the time left, and the docstring
  says so. Do not read it as a countdown.
- **`runtime unload` needs exactly one of an id or `--all`.** `run_unload`
  raises `RuntimeCommandError` otherwise and unloads nothing. `unload_all`
  asks `running()` first so it can say which ids it unloaded.
- **Doctor checks are WARN, never FAIL.** `ModelFilesCheck` warns when a
  registered file is not in the models folder and names `model pull <alias>`
  or `model remove <alias> --all` (`fix_clause`; no `source` gets a different
  clause). Files in a subfolder are counted as "not checked". Not being able
  to list is a "skipped" WARN. `ModelsFolderCheck` compares
  `CRISOL_MODELS_DIR` with the `MODELS_DIR` in the compose `.env`, and
  `normalize` resolves a relative one against the right base (fix `b884b29`:
  one `.env` reader, `build_compose_env`; relative paths resolve from the
  compose folder as Compose does, and Crisol's own from the working
  directory). With `runtime: fake` both return a skip.
- **The orphan hint (`9269689`).** An orphaned GPU process now points at
  `crisol runtime unload --all` before anything harsher.
- **`ui start` with our own stack (`6bdd65a`).** A busy port 3001 is fine if
  the Compose project's own `open-webui` holds it
  (`_require_own_service` runs `ps --status running -q`). Otherwise it raises
  `UiError`. If docker cannot answer, the message says the holder is unknown.
- **MoE placeholder moved (`428b31b`).** `code-moe` was a live registry
  entry with a file nobody had. It is now an example in
  `docs/examples/models-moe.yaml`, so the shipped registry has only models
  that exist.
- **Default model first (`0db458a`).** `default_first` moves the
  `default_model` setting's entry to the top of `model list` and marks it
  `(default)`. The file order, which is the priority order, does not change.

## Things to find in the code

- Which line of `compose.yaml` fixes the rename trap, and which test proves
  it? Which marker keeps that test out of CI?
- What does `run_apply` do first when a model is running, and which flag
  skips it?
- What are the three values `config_state` can return, and does it call the
  runtime?
- What does `run_unload` do with neither an id nor `--all`? With both?
- What does `model_line` print when `model.ttl` is `None`?
- Where does `scan_files` skip names with a subfolder, and how does that
  show in the PASS message?
- What does `ModelFilesCheck` return when `files` is `None`?
- Where is the `.env` for the folder check found, and what happens when it
  has no `MODELS_DIR`?
- How does `UiController.up` tell Crisol's open-webui from someone else's?
- What does `default_first` do if the default alias is not registered?

## Not verified against a real server

- `model apply` and the reload against a real running llama-swap with a
  loaded model. Only `test_live_config_reload.py` touches a real container,
  and it has no GPU or model; it was written to be run by hand with `-m
  slow`, and CI skips it.
- `runtime status` and `unload` against real `/running` and unload
  endpoints: tests use the fake runtime.
- `ui start` when the port is held by the real stack: `docker compose ps` is
  faked.
- The 2 second reload time is the image's watcher behavior as documented,
  not measured here.

## Quiz questions

1. Why does a single-file bind mount miss a config written by rename?
2. Why do `add|set|remove` not write `llama-swap.yaml`, and which command
   does?
3. What does the number in `runtime status` mean: time left or the
   configured ttl?
4. Why are the doctor model checks WARN and not FAIL?
5. What are the two folders `ModelsFolderCheck` compares, and which base
   does each relative path resolve from?
6. What did `ui start` do before `6bdd65a` when its own stack was running?
7. What is the cost of mounting the whole `deploy/runtime` folder?
8. Does moving the default model to the top of `model list` change which
   model is the default for a role? Why not?
