# Walkthrough: editor connect commands (Phase 5, checkpoint A)

Plan commits 74-79, 86 and 87 on branch `phase-5`, plus fix `40628dd`, the
fix and test batches after review, and the `--write` work (below). See them with
`git log --oneline main..phase-5`.

After this, `crisol connect continue` and `crisol connect copilot` print the
config an editor needs to use the local models. They write no file unless you
pass `--write`, which merges the models into the editor's own file with a
backup (see "The `--write` work"). Everything is tested with fakes, golden
files and temp directories. Nothing was tried in a real VS Code
(see "Unverified").

## The big picture

```mermaid
flowchart LR
    yaml["config/models.yaml"] --> reg["infrastructure/registry<br/>YamlModelRegistry, fields.py"]
    reg --> src["bootstrap.py<br/>build_editor_source"]
    src --> cli["entrypoints/cli/connect.py<br/>continue, copilot"]
    cli --> ee["application/editor_entries.py<br/>editor_entries"]
    ee --> lc["application/launch_command.py<br/>effective_command, has_flag"]
    cli --> port["application/editor_integration.py<br/>EditorIntegration"]
    boot["bootstrap.py<br/>build_editors"] --> rc["infrastructure/editors/continue_editor.py<br/>ContinueIntegration"]
    boot --> rp["infrastructure/editors/copilot_editor.py<br/>CopilotIntegration"]
    rc -.-> port
    rp -.-> port
    rc --> su["domain/server_url.py<br/>normalise_base_url"]
    rp --> su
    lsc["llama_swap_config.py"] --> lc
    dom["domain/models.py<br/>EditorRole, ModelCapability"] -.-> reg
    dom -.-> ee
```

Layers touched: `domain` (two enums, two `ModelSpec` fields, one port
invariant, the editor value types), `infrastructure/registry` (read and write
the new keys), `infrastructure/editors` (the two adapters), `application`
(entries and the `EditorIntegration` port), `entrypoints` (the `connect`
group), and `bootstrap.py` (the builders). The editor port and the adapters
were first free functions in `application`; plan commit 89 (ADR-0030) moved
them behind the port. The text below says where each piece is now.

## Reading order

1. [domain/models.py](../../src/crisol/domain/models.py): `EditorRole`,
   `ModelCapability`, `DEFAULT_EDITOR_ROLES`, `ModelSpec.check_editor_fields`.
   The port invariant is in [domain/ports.py](../../src/crisol/domain/ports.py)
   (`ModelRegistry` docstring).
2. [registry/fields.py](../../src/crisol/infrastructure/registry/fields.py):
   `parse_editor_roles`, `parse_capabilities`, `parse_enum_list`. Then
   `yaml_registry.py` and `yaml_writer.py` for how the keys flow through.
3. [launch_command.py](../../src/crisol/application/launch_command.py):
   `expand`, `build_cmd`, `effective_command`, `has_flag`.
4. [editor_entries.py](../../src/crisol/application/editor_entries.py):
   `editor_entries`, then `keep`, `build_entry`, `capabilities_of`,
   `base_names`, `display_name`.
5. [server_url.py](../../src/crisol/domain/server_url.py):
   `normalise_base_url`, and [editors.py](../../src/crisol/domain/editors.py):
   `EditorEntry`, `VsCodeEdition`, `MergeResult`, `InvalidEditorConfig`.
6. [editor_integration.py](../../src/crisol/application/editor_integration.py):
   the `EditorIntegration` port (`name`, `render`, `locate`, `merge`,
   `check`). Then the adapters in
   [continue_editor.py](../../src/crisol/infrastructure/editors/continue_editor.py)
   and
   [copilot_editor.py](../../src/crisol/infrastructure/editors/copilot_editor.py):
   the class first, then `render_continue_config`, `render_copilot_config`,
   each `model_item`.
7. [connect.py](../../src/crisol/entrypoints/cli/connect.py): `rendered`,
   `invalid_hint`, `build_entries`; and `build_editor_source` and
   `build_editors` in [bootstrap.py](../../src/crisol/bootstrap.py).
8. The golden files in `tests/unit/infrastructure/editors/golden/`
   (`continue_config.yaml`, `copilot_config.json`) show the exact output.

Then the tests in the same order. The registry contract
(`tests/contracts/test_model_registry.py`) now covers the editor fields.

## Decisions worth understanding

- **Tri-state capabilities.** `ModelSpec.capabilities` is `None` (not
  declared), a tuple, or `()` (explicit opt-out). `None` means "derive it":
  `capabilities_of` gives `tool_use` when the effective command has `--jinja`.
  `[]` in the yaml means none, even with `--jinja`. That opt-out is what fix
  `40628dd` added; before it, a model with `--jinja` could not say "no".
- **Editor roles are not model roles.** `EditorRole` (chat, edit, apply,
  autocomplete) is separate from `ModelRole`. Default is chat, edit, apply;
  `autocomplete` is never on by default. Presets inherit the base's roles.
- **EditorEntry display names.** The name comes from the id, not from the
  yaml: `qwen3-8b-q4_k_m` becomes "Qwen3 8B". If two bases would clash, the
  quant is appended ("Qwen3 8B Q4_K_M"). A preset is "<base> · <preset>"
  (flat, not nested). An id that does not parse is shown as it is. The rule is
  in the module docstring of `editor_entries.py`.
- **`launch_command` extraction.** `expand` and `build_cmd` moved out of
  `llama_swap_config.py` so the config generator and the entries read one
  command. `effective_command` expands the `${base}` macro with the shared
  base, so a `--jinja` in the shared flags counts. `has_flag` compares whole
  words, so `--jinja-foo` does not match.
- **`server_url`.** `normalise_base_url` gives exactly one `/v1` and no trailing
  slash, whatever the setting (`http://h:8080`, `.../v1/`). Both renderers
  share it (refactor `88c248b`). A custom `base_url` is honoured.
- **Renderers are pure.** Entries, URL and key in; text out; same input, same
  text. Continue is YAML with a comment header; Copilot is a JSON array with one group, which takes
  no comments, so the paste instructions are separate
  (`copilot_instructions`) and go to standard error.
- **Connect commands print by default.** Standard output holds the document
  alone, so it can be redirected; only `--write` touches a file. Errors exit 1 through `rendered`: unknown model,
  invalid or empty registry, or a missing `context_length`, each with a hint.
- **Needs the yaml registry.** With the fake registry, `connect` has one model
  and no shared settings. `invalid_hint` tells you to set
  `CRISOL_REGISTRY=yaml` (fix `4d5ab92`).
- **Clear errors, not asserts.** `editor_entries` raises `ValueError` for a
  missing context length (fix `08af970`), which `rendered` turns into exit 1.

## The `--write` work

Commits after the first checkpoint A report (`git show <hash>`):

- `343e548` the Continue config carries Crisol's version, not a made-up
  `1.0.0`.
- `1dac1f5` `connect continue --write` (plan commit 79): merge into
  `~/.continue/config.yaml` with a backup.
- `7d609c6` the Copilot fragment is a `customendpoint` group, the shape VS
  Code writes (no `apiKey`; the URL rule checked against a file VS Code 1.150.0
  wrote).
- `e3698f8` `connect copilot --write` and `--editor`, which the plan did not
  list.
- Then the safe-write batch: one shared `safe_write` for both commands
  (backup, checked temp file, mtime and size guard, atomic swap), symlinks
  followed, non-UTF-8 refused, blank `chatLanguageModels.json` as `[]`, and
  the Continue write moved out of `connect.py` into its own module (now
  `editor_write.py`, shared by both commands).

New modules, in reading order:

1. [continue_editor.py](../../src/crisol/infrastructure/editors/continue_editor.py):
   `merge_continue_config` (pure: keys and models kept, same name skipped or
   replaced) and `validate_continue_write` (the check of the temp file).
2. [copilot_editor.py](../../src/crisol/infrastructure/editors/copilot_editor.py):
   the same for the JSON array; our group is the `customendpoint` one named
   Crisol, placeholders (empty `id`) are dropped, strict JSON only.
3. The same file, `copilot_config_path`: the
   default file per platform and edition (`~/.config/Code/User/` on Linux with
   `XDG_CONFIG_HOME`, `~/Library/Application Support/Code/User/` on macOS,
   `%APPDATA%\Code\User\` on Windows; `Code`, `Code - Insiders`, `VSCodium`).
4. [safe_write.py](../../src/crisol/infrastructure/files/safe_write.py): the
   routine. Read, `edit`, temp file in the real file's directory, fsync,
   `check` on the re-read temp, backup (name claimed with `O_EXCL`, never
   overwrites), mtime and size compared with the read, `os.replace`.
5. [safe_edit.py](../../src/crisol/entrypoints/cli/safe_edit.py) and
   [editor_write.py](../../src/crisol/entrypoints/cli/editor_write.py): run
   the routine with whichever `EditorIntegration` the command picked, turn its
   errors into exit 1, build the summary.

Decisions worth understanding:

- **Layering.** Entrypoints cannot import infrastructure, and atomic writes
  belong in infrastructure, so `safe_write` lives in
  `infrastructure/files/` and reaches the commands through
  `bootstrap.build_safe_writer`. The types (`Edit`, `Check`, `SafeWriter`) are
  in `application/safe_write.py`. The merge and check functions are the
  parameters, so there is one procedure and two users.
- **Why a new routine and not `atomic_write.py`.** That one writes only when
  the content changed and has no hook to check the temp file before the
  replace, no backup and no race guard; it is for generated configs.
- **Symlinks.** The path is resolved first, so the temp file and the swap are
  in the real file's directory and the link stays a link. A link to a missing
  file is an error (exit 1), not a new file.
- **Race with VS Code.** The guard compares mtime and size just before the
  swap; a save in the few microseconds after is not caught (documented in
  `docs/runtime.md`).
- **Named VS Code profiles are not detected.** They live under
  `User/profiles/<id>/`; use `--path`.
- **JSONC is refused on purpose.** A `chatLanguageModels.json` with `//`
  comments exits 1 untouched: rewriting strict JSON would drop the comments.
  In `config.yaml` comments are lost on rewrite and the backup keeps them.

## Unverified

Marked UNVERIFIED in the code and in `docs/runtime.md`:

- Copilot: the layout and the `url` rule were later checked against a file
  VS Code 1.150.0 wrote (an array with one `customendpoint` group, no
  `apiKey` in our output). Still UNVERIFIED: `maxOutputTokens`, whether a
  key is needed and tool-calling quality. See `INSTRUCTIONS` in
  `application/copilot_instructions.py`.
- Continue: the generated `config.yaml` follows schema v1 from memory of the
  docs; it was not loaded by a real Continue.
- That llama-swap accepts the printed model ids from a real editor.

## Things to find in the code

- Which test shows that `capabilities: []` beats `--jinja` in the command?
  Start at `capabilities_of`.
- Why does `keep` still list a preset that was named with `--model` when
  `--presets` is off?
- What does `display_name` return for an id that is not canonical, and
  where is "canonical" defined?
- Where is the `${base}` macro expanded, and what happens to `has_flag` if
  it were not?
- Why does `copilot_instructions` go to standard error and not into the
  JSON?
- Which function turns a `ModelNotFound` into an exit code, and what does
  the user see?
- How does `build_editor_source` differ for `registry: yaml` and the fake?
- Where does the yaml writer keep `editor_roles` and `capabilities` when a
  model is edited with `crisol model set`?
