# Walkthrough: editor connect commands (Phase 5, checkpoint A)

Plan commits 74-78, 86 and 87 on branch `phase-5`, plus fix `40628dd` and the
fix and test batches after review. See them with
`git log --oneline main..phase-5`.

After this, `crisol connect continue` and `crisol connect copilot` print the
config an editor needs to use the local models. They write no file. Everything
is tested with fakes and golden files. Nothing was tried in a real VS Code
(see "Unverified").

## The big picture

```mermaid
flowchart LR
    yaml["config/models.yaml"] --> reg["infrastructure/registry<br/>YamlModelRegistry, fields.py"]
    reg --> src["bootstrap.py<br/>build_editor_source"]
    src --> cli["entrypoints/cli/connect.py<br/>continue, copilot"]
    cli --> ee["application/editor_entries.py<br/>editor_entries"]
    ee --> lc["application/launch_command.py<br/>effective_command, has_flag"]
    cli --> rc["continue_config.py<br/>render_continue_config"]
    cli --> rp["copilot_config.py<br/>render_copilot_config"]
    rc --> su["server_url.py<br/>normalise_base_url"]
    rp --> su
    lsc["llama_swap_config.py"] --> lc
    dom["domain/models.py<br/>EditorRole, ModelCapability"] -.-> reg
    dom -.-> ee
```

Layers touched: `domain` (two enums, two `ModelSpec` fields, one port
invariant), `infrastructure/registry` (read and write the new keys),
`application` (entries, renderers, two shared helpers), `entrypoints` (the
`connect` group), and `bootstrap.py` (the one new builder).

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
5. [server_url.py](../../src/crisol/application/server_url.py):
   `normalise_base_url`.
6. [continue_config.py](../../src/crisol/application/continue_config.py) and
   [copilot_config.py](../../src/crisol/application/copilot_config.py):
   `render_continue_config`, `render_copilot_config`, each `model_item`.
7. [connect.py](../../src/crisol/entrypoints/cli/connect.py): `rendered`,
   `invalid_hint`, `build_entries`; and `build_editor_source` in
   [bootstrap.py](../../src/crisol/bootstrap.py).
8. The golden files in `tests/unit/application/golden/`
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
- **Connect commands only print.** Standard output holds the document alone, so
  it can be redirected. Errors exit 1 through `rendered`: unknown model,
  invalid or empty registry, or a missing `context_length`, each with a hint.
- **Needs the yaml registry.** With the fake registry, `connect` has one model
  and no shared settings. `invalid_hint` tells you to set
  `CRISOL_REGISTRY=yaml` (fix `4d5ab92`).
- **Clear errors, not asserts.** `editor_entries` raises `ValueError` for a
  missing context length (fix `08af970`), which `rendered` turns into exit 1.

## Unverified

Marked UNVERIFIED in the code and in `docs/runtime.md`:

- Copilot: the layout and the `url` rule were later checked against a file
  VS Code 1.150.0 wrote (an array with one `customendpoint` group, no
  `apiKey` in our output). Still UNVERIFIED: `maxOutputTokens`, whether a
  key is needed and tool-calling quality. See `INSTRUCTIONS` in
  `copilot_config.py`.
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
