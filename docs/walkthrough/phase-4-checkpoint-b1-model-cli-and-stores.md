# Walkthrough: model CLI and real model stores (Phase 4, checkpoint B1)

Plan commits 62-68 (`96eeb13` to `14c542f`), then the fix and test
commits after them (`222d97d` to `2a403fd`). See them with
`git log --oneline 6a21a21..HEAD`. The ADRs touched are 0024, 0025, 0026,
0027 and 0028 (edited in `2a403fd`; no new ADR).

Checkpoint A built the pieces and called them only from tests. This
checkpoint wires them: two real `ModelStore` adapters, the `model_download`
setting, and the `crisol model` commands `list`, `show`, `pull`, `add`, `set`,
`remove` and `apply`. Everything is tested with fakes or fake HTTP; real downloads
and real llama-swap are **not verified** (see the last section).

## The big picture

The commands and the use case behind each.

```mermaid
flowchart LR
    cli["entrypoints/cli/model.py, model_pull.py<br/>list show pull add set remove apply"]
    pull["application/model_pull.py<br/>plan_pull, read_remote_header"]
    edit["application/model_edit.py<br/>run_edit"]
    rem["application/model_remove.py<br/>run_remove"]
    app["application/model_apply.py<br/>run_apply"]
    show["application/model_show.py,<br/>model_list.py"]

    cli --> pull
    cli --> edit
    cli --> rem
    cli --> app
    cli --> show
```

Download: the `model_download` setting picks the adapter that implements
`ModelStore`, which `plan_pull` uses.

```mermaid
flowchart LR
    pull["application/model_pull.py<br/>plan_pull"]
    port["domain/ports.py<br/>ModelStore + read_head"]
    http["modelstore/http_store.py<br/>HttpModelStore"]
    hub["modelstore/hub_store.py<br/>HubModelStore"]
    boot["bootstrap.py<br/>build_model_store"]

    pull --> port
    http -.->|implements| port
    hub -.->|implements| port
    boot -->|"model_download"| http
    boot -->|"model_download"| hub
```

Edits and a truncated header.

```mermaid
flowchart LR
    edit["application/model_edit.py<br/>run_edit"]
    rem["application/model_remove.py<br/>run_remove"]
    yw["registry/yaml_writer.py<br/>splice_entry, delete_entry"]
    rd["gguf/reader.py"]
    err["domain/errors.py<br/>TruncatedGguf"]
    pull["application/model_pull.py"]

    edit --> yw
    rem --> yw
    rd -->|raises| err -->|handled by| pull
```

The commands hold no logic: they parse options, call a `run_*` or `plan_*`
function in `application`, print the result and turn errors into exit code
1. `bootstrap.py` is the only place that picks a store.

## Reading order

1. [domain/ports.py](../../src/crisol/domain/ports.py) `ModelStore`:
   the new `read_head(source, length)` and its invariants.
2. [domain/model_files.py](../../src/crisol/domain/model_files.py)
   (`ModelSource` now rejects unsafe repos and revisions) and
   [domain/errors.py](../../src/crisol/domain/errors.py) (`TruncatedGguf`).
3. [infrastructure/modelstore/http_store.py](../../src/crisol/infrastructure/modelstore/http_store.py):
   `HttpModelStore`, then `fetch_part`, `prepare_part`, `write_part`,
   `verify_part`, `replace_file`.
4. [infrastructure/modelstore/hub_store.py](../../src/crisol/infrastructure/modelstore/hub_store.py):
   `HubModelStore`, `load_hub`, `run_download`, `partial_bytes`.
5. [config/settings.py](../../src/crisol/config/settings.py)
   `model_download`, then `build_model_store` in
   [bootstrap/models.py](../../src/crisol/bootstrap/models.py) (a package since 0.9.0, ADR-0037).
6. [entrypoints/cli/model.py](../../src/crisol/entrypoints/cli/model.py):
   `list_command`, `show_command`, with
   [application/model_list.py](../../src/crisol/application/model_list.py),
   [model_show.py](../../src/crisol/application/model_show.py) (`render_show`)
   and [model_catalog.py](../../src/crisol/application/model_catalog.py).
7. Pull: [application/model_pull.py](../../src/crisol/application/model_pull.py)
   (`plan_pull`, `pullable_source`, `read_remote_header`, `refusal`), then
   `pull_command`, `run_pull`, `skips_check` in `cli/model_pull.py` (it was in `cli/model.py` at this checkpoint).
   [gguf/reader.py](../../src/crisol/infrastructure/gguf/reader.py) for where
   `TruncatedGguf` is raised.
8. Add/set: [application/model_edit.py](../../src/crisol/application/model_edit.py)
   (`run_edit`, `plan_edit`), then
   [registry/yaml_writer.py](../../src/crisol/infrastructure/registry/yaml_writer.py)
   (`splice_entry`, `item_span`, `emit_entry`, `join_lines`).
9. Remove: [application/model_remove.py](../../src/crisol/application/model_remove.py)
   (`run_remove`, `check_scope`, `plan_base`, `file_to_delete`,
   `check_not_loaded`, `write_models_part`, `delete_file`) and `delete_entry`
   in `yaml_writer.py`.
10. Apply (68b, 68c): [application/model_apply.py](../../src/crisol/application/model_apply.py)
    (`run_apply`, `agree_to_unload`, `config_state`), then `apply_command` and
    `report_config_state` in `cli/model.py`, and `build_apply_tools` in
    `bootstrap.py`.

Tests: `tests/contracts/test_model_store.py` (now runs the fake and both real
stores, with support files `http_model_store_support.py` and
`hub_model_store_support.py`), `tests/unit/infrastructure/modelstore/`,
`tests/unit/application/test_model_{pull,edit,remove,show,list}.py`,
`tests/unit/infrastructure/registry/test_yaml_writer.py`,
`tests/unit/entrypoints/cli/test_model*.py`, `tests/unit/test_bootstrap.py`.

## Decisions worth understanding

- **Two stores, one explicit choice, no fallback (ADR-0026).**
  `HttpModelStore` uses `httpx` only (a base dependency): a HEAD for size and
  SHA-256 (from the `x-linked-size` and `x-linked-etag` headers), a ranged GET to resume a `.part` file,
  a SHA-256 check, then an atomic rename. `HubModelStore` wraps
  `huggingface_hub` (extra `crisol[hf]`), imported lazily in `load_hub`; if it
  is missing the first use raises `ModelStoreError` with the install command.
  Why no fallback: a silent switch would change where files come from, which
  cache layout is used and which errors you see, and it would hide a broken
  install. If you choose `hub` and it is missing, you are told.
- **`model_download` is a setting, not a flag.** `Settings.model_download` is
  `"http"` (default), `"hub"` or `"fake"`. `build_model_store` is a plain
  three-way choice; building the hub store does not import the library.
- **`list` and `show` only read.** `list` prints one row per base and per
  preset with whether the file is on disk. `show <id>` prints effective
  parameters (preset merged over base, via `with_preset`) and the numbers
  saved in `bench.csv`. A missing bench file is not an error.
- **`pull` checks the fit from a ranged head.** `plan_pull` asks the store for
  `inspect`, then `read_remote_header` reads the first 4 MiB with the new
  `ModelStore.read_head`. If the parser raises `TruncatedGguf` (valid so far,
  metadata not finished), the head doubles up to 64 MiB, then raises an
  `InvalidGguf` that names `--force`. `TruncatedGguf` subclasses `InvalidGguf`
  so old callers still catch it, but the retry loop can tell "need more bytes"
  from "malformed". The worst case is about 124 MiB of ranged traffic
  (4+8+16+32+64; ADR-0025). `read_head` was added to the port in this
  checkpoint because only `pull` needs it; the fake, both stores and the
  contract test implement it. The `HeaderParser` is passed in as a function so
  `application` does not import the infrastructure reader.
- **`--force`, `--dry-run`, `--vram`.** `refusal` returns a message when the
  model does not fit and there is no `--force`; a model that was not estimated
  (`--n-cpu-moe`) counts as fitting. `--dry-run` stops after the plan.
  `skips_check` (fix `d250ee2`): `--force` without `--vram` skips the VRAM
  lookup entirely, so it works with no GPU. `--force --vram X` still checks.
  `pullable_source` (fix `222d97d`) refuses when the spec's `file` differs
  from the source file, because the download is saved under the source name
  while llama-swap loads `file`.
- **`add`/`set` splice text, they do not re-dump YAML.** `yaml_writer.py`
  finds the entry's line span from PyYAML node marks (`item_span`) and
  replaces or appends only those lines (`splice_entry`), so comments and
  layout elsewhere in `models.yaml` survive. `emit_entry` renders a spec
  with fixed field order. `join_lines` keeps CRLF if the file has it (fix
  `82b9b13`). `parse_models_text` validates a candidate text by parsing it
  with the real `YamlModelRegistry` in a scratch directory.
- **`add|set|remove` only edit `models.yaml`; `model apply` writes the
  llama-swap config (commits 68a-68c, ADR-0024 update 2026-12-18).** Any
  write to `llama-swap.yaml` makes llama-swap reload and unload the running
  model, so editing the registry must not do it. `run_edit` parses the new
  text through the registry (an invalid file is never written) and writes
  `models.yaml` only. `model apply` generates the config, validates it
  through `write_validated`, writes it atomically only if it changed, and
  asks first when a model is running. `model list` says when the config is
  out of date. Until commit 71 `apply` prints a recreate hint, because the
  single-file mount hides our rename write from the watcher that the image
  entrypoint enables (ADR-0024, ADR-0028).
- **`remove` has explicit scope.** `--file` deletes the GGUF, `--presets`
  drops all presets, `--all` does file, presets and the entry. `check_scope`
  rejects no flag at all (so a bare `remove` never deletes anything) and
  `--all` mixed with the others. A preset id (`base:preset`) takes no flag
  and removes only that preset. Refusals, in the order they are checked:
  unknown model; flags on a preset id; no file set; the file is also used by
  another entry (`file_to_delete`); no presets to remove; the model or, for a
  base, any of its presets is loaded (`check_not_loaded`: if the runtime
  cannot be asked, that is a refusal too, never skipped); the file is not on
  disk (`settle_missing_file`).
- **`remove` write order: `models.yaml`, then the file.** The GGUF is
  deleted last because it is the only irreversible step. Each later failure
  says what already changed (fix `e72e9a9`; `write_models_checked`,
  `delete_file`): for example "models.yaml was already changed" or
  "delete X by hand". Deleting an entry also removes the comment block right
  above it (`bf7b358`).
- **`ModelSource` validates for URLs (`4c6323e`).** `repo` must be
  `owner/name`; `revision` only letters, digits, `. _ - /` with no `..`, so a
  value cannot change the request path.
- **`bootstrap` finds `compose.yaml` next to the llama-swap config
  (`b342470`)**, not in the current directory.
- **The test-only commits** (`c5d4003` to `e232a3b`) add edge cases found by
  `crisol-reviewer` and `mutation-checker`: range and resume in the HTTP
  store, thread failures in the hub store, window doubling, CRLF, aliases.
  `c5d4003` is a refactor to plain functions in the stores; no behavior
  change.

## Things to find in the code

- Where does `build_model_store` decide, and what does it return for
  `"fake"`? Which test (in `tests/unit/test_bootstrap.py`) pins that `hub` never falls back to http?
- Which function doubles the head, and which exception makes it stop doubling?
- What does `skips_check` return for `--force --vram 8GiB`, and why?
- Which function compares `spec.file` with `source.file`, and what does the
  message tell you to run?
- Where does `splice_entry` decide between replacing and appending?
- Why does `run_edit` no longer call `write_config`, and which command does?
- Which function refuses `remove --all --file`? And one that is a preset id
  with `--file`?
- What does `delete_file` say when the file cannot be deleted after both
  files were written?
- How does `HttpModelStore` make sure a half download never appears in
  `files()`?
- Why does `HubModelStore` report progress by looking at a file size?

## Known limits

- Hub progress depends on the library's `.incomplete` file layout; every
  library error becomes `SourceUnavailable`.
- Splice editing relies on `models:` being a block list; a flow list or
  odd layout raises "cannot edit models.yaml", it is not rewritten.
- `model apply` asks before a write that unloads a running model; the
  recreate hint it prints goes away after commit 71 (B2). The doctor
  `RESTART_HINT` is stale in the same way (B2, commit 70 area).
- The fit check keeps the two-point calibration of checkpoint A.
- With `runtime: fake` (the default) `apply` never asks and `remove --file`
  never refuses, even if llama-swap is really running.
- A second `apply` after a first says "already up to date" while the
  container may still serve the old config until it is recreated (until
  commit 71).
- `remove` is not atomic across three files; it orders the steps and reports
  what changed.

## Not verified against a real server

- Real downloads from Hugging Face with either store: all tests use a fake
  HTTP transport or a fake hub module. Resume after a real interruption and
  the real `x-linked-*` headers are unchecked.
- A real ranged read of a GGUF head (4 MiB first window) on real repos.
- `model apply` against a running llama-swap through `docker exec`
  (the validate step uses a fake runner in unit tests).
- `remove` refusing while a model is really loaded (the runtime is faked).

## Quiz questions

1. Why is there no fallback from `hub` to `http`?
2. Why is `TruncatedGguf` a separate class from `InvalidGguf`?
3. What is the largest amount of head data `pull` can request, and what
   happens after that?
4. `crisol model pull X --force` on a machine without a GPU: what happens?
   And with `--force --vram 4GiB`?
5. Why do `add|set|remove` not write the llama-swap config, and what does
   `model list` show when the two files differ?
6. Why is the GGUF file deleted last in `remove`?
7. What does `remove X --presets` do on a model with no presets? And
   `remove X --all` on the same model?
8. Why does the writer splice lines instead of loading and dumping YAML?
