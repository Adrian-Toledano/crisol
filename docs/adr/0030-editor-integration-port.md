# ADR-0030: EditorIntegration port with Continue and Copilot adapters

- Status: Accepted (approved by the user)
- Date: Accepted 2026-12-18; placement amended 2026-12-19

## Context

The user asked for an adapter (ports and adapters, hexagonal) so Crisol can
configure the local models for different editors. For now there is one family,
VS Code, with two clients: Continue.dev and the Copilot Chat custom endpoint.
They are two adapters of the VS Code family. Other editors come later.

Phase 5 checkpoint A built both clients as free functions, side by side
(plan §4, Phase 5):

| Operation | Continue | Copilot |
| --- | --- | --- |
| render | `render_continue_config` (`application/continue_config.py`) | `render_copilot_config` (`application/copilot_config.py`) |
| locate | `DEFAULT_CONFIG = Path("~/.continue/config.yaml")`, a constant in `entrypoints/cli/connect.py` | `copilot_config_path(edition, platform, env, home)` (`application/copilot_paths.py`) |
| merge | `merge_continue_config` returns `ContinueMerge` | `merge_copilot_config` returns `CopilotMerge` |
| check | `validate_continue_write` | `validate_copilot_write` |
| write | `write_continue_config` (`entrypoints/cli/continue_write.py`) | `write_copilot_config` (`entrypoints/cli/copilot_write.py`) |

Both writes already call one shared routine, `SafeWriter`
(`application/safe_write.py`, built by `bootstrap.build_safe_writer`): a backup,
a checked temp file, an mtime and size guard and an atomic swap.

The two merge results have the same shape, except that `CopilotMerge` also has
`dropped` and `changed`. The two CLI write modules repeat the same steps. A third
editor would copy a fifth and sixth file. Nothing selects an editor by name
today.

CLAUDE.md rules that bind the design: a port is defined only in the phase that
first uses it (plan §0, P4); `domain` is stdlib only; a new port is a stop
condition that needs the user's approval before any code; ports get a contract
test over every implementation; only `bootstrap` (a package since ADR-0037) builds adapters.

## Decision

Add a port `EditorIntegration` (a `Protocol`) and make Continue and
Copilot its two adapters, without changing what `connect continue` and
`connect copilot` do. This is a refactor; its plan commit is 89 (checkpoint B,
first).

Operations: the ones the current code already has, no more.

- `name` (a read-only property): the id a command or a registry can select, such
  as `continue` or `copilot`.
- `render(entries, base_url, version) -> str`: the config text for the editor.
- `locate(edition, platform, env, home) -> Path`: the default file. The edition
  is the VS Code build (`VsCodeEdition`); Continue ignores it today, because it
  has one fixed path.
- `merge(existing_text, rendered, replace) -> MergeResult`: merge the rendered
  models into an existing file.
- `check(written, original, rendered) -> None`: raise when a written file is
  not usable. It is the `check` callback of `SafeWriter`.

`MergeResult` is one frozen, slotted dataclass: `text`, `added`, `skipped`,
`replaced`, `dropped` (0 for Continue) and `changed`. It replaces
`ContinueMerge` and `CopilotMerge`. For Continue, `changed` is "a model
was added or replaced"; for Copilot, "the document differs".

Where the code goes (the user's decision):

- The port, `EditorIntegration`, and the types it names are in the domain:
  the `Protocol` in `domain/ports.py` and the types in `domain/editors.py`.
  The first proposal put the port in the `application` layer, next to
  `SafeWriter`; it was corrected because every port lives in
  `domain/ports.py`. `application` keeps `editor_entries.py` and
  `safe_write.py`.
- The adapters are in `infrastructure/editors/`, one module per editor
  (`continue_editor.py`, `copilot_editor.py`; `continue` is a Python keyword).
  They hold the code that knows the outside format: render, locate the path,
  merge and check. The pure functions of `continue_config`, `continue_merge`,
  `copilot_config`, `copilot_merge` and `copilot_paths` move into them, with
  their tests.
- The two CLI write modules collapse into one write function that takes an
  `EditorIntegration` and uses the `SafeWriter`.
- The entrypoints reach the adapters only through `bootstrap.build_editors`
  and the port type.

Wiring: `bootstrap` (a package since ADR-0037) builds both adapters (a `build_editors` function that
returns them by name) and passes them, with the existing `build_safe_writer()`
result, to the CLI through the container. The safe-write routine stays a
separate injected callable, not a method of the port, because it is the same for
every editor. Adapters never touch the disk.

Contract test: `tests/contracts/test_editor_integration.py`, parametrized over
every adapter (the two real ones and any fake). It checks, per adapter: `name`
is non-empty and unique; `render` is deterministic and contains every entry
name; `locate` returns an absolute path ending in the editor's file name;
`merge` into an empty text adds all, a second merge of the same text changes
nothing (`changed` is false, all skipped), `replace=True` reports `replaced`;
`merge` rejects an invalid existing file; `check` accepts a good merge result
and rejects a text that lost a key from the original. Model-generated content is
never asserted. A `FakeEditorIntegration` goes in
`src/crisol/infrastructure/fakes/` if a CLI test needs one. No CLI test
needed one (the CLI tests use the real adapters), so no fake was built.

Layers, and why: dependencies point inward (`domain`, then `application`,
then `infrastructure` and `entrypoints`). The CLI cannot import
`infrastructure`, so it needs a type below it to call the editors through.
The adapters know the outside world (the YAML and JSON formats, VS Code's
folders), so they are infrastructure. The port is a contract between the
two, and every port lives in `domain/ports.py`, so it goes there with the
types it names. The first proposal put it in `application`, like
`SafeWriter`; that was corrected (2026-12-19) for consistency.

One consequence: the import-linter contract "Infrastructure does not reach
up" forbids `infrastructure` from importing `application`. The adapters take
and return shared value types, so those types go down into `domain` (stdlib
only) with the port, and the contract stays as it is: `EditorEntry` (moved from
`application/editor_entries.py`), `VsCodeEdition`, `MergeResult`, one
`InvalidEditorConfig` error (it replaces `InvalidContinueConfig` and
`InvalidCopilotConfig`) and `normalise_base_url` (the pure URL helper). The
adapters satisfy the `Protocol` by shape (the contract harness types
them as `EditorIntegration`, so mypy checks it) and import nothing from
`application`. The paste instructions of `connect copilot` (text only) stay
in `application`, because the CLI prints them.

Behavior is unchanged. `changed` keeps its meaning per adapter: for Continue
it is "something was added or replaced" (not `text != existing_text`, which
would rewrite a file only to drop its comments); for Copilot it is "the
document differs".

Since: v0.5.0.

## Alternatives considered

- Leave the functions as they are. Rejected for the user's goal (the user asked
  for an adapter), but it is the cheapest: two editors work and are tested.
  Adding a third editor would copy the CLI modules, and nothing could list the
  editors.
- One class per editor family (a `VsCodeIntegration` that holds Continue and
  Copilot as modes). Rejected: Continue and Copilot differ in file format, path
  and merge rules, and they are separate commands today. One adapter per file
  format is the unit that varies. The family stays visible through the shared
  `VsCodeEdition` parameter of `locate`.
- A base class instead of a Protocol. Rejected: the code base uses Protocol
  ports, and the adapters share no code, only a shape.

## Consequences

- A new editor is one adapter, one contract-test entry and one line in
  `build_editors`; the CLI does not change.
- One merge result type and one write function replace two copies. The CLI
  summary lines read `MergeResult`, so their tests move with it.
- The adapters are thin, so there is more indirection for two editors than
  before. This is the cost of the user's request.
- The port has parameters that one adapter ignores (`edition` for Continue).
  If a third editor needs another input, `locate` may need a small typed object
  instead of four arguments.
- A behavior-neutral refactor must keep the existing golden files and CLI tests
  passing unchanged; any change to them in commit 89 is a sign of drift.
- Reviewers should reject a commit 89 that changes the output, the exit codes or
  the write safety rules of `connect continue|copilot`.

## Decisions on the open questions

The user answered on 2026-12-18:

1. Generic command: no. There is no `crisol connect <name>` and no new
   command or option; `connect continue|copilot` stay as they are.
2. Layer: the port in `domain/ports.py`, the adapters in `infrastructure/editors/`
   (see above).
3. Contract test scope: narrow. `tests/contracts/test_editor_integration.py`
   runs over both adapters: `render` returns text that parses in the
   adapter's format; `merge` adds models and keeps other entries; merging the
   same content again reports `changed` false; `check` rejects a damaged
   write. The CLI summaries and the safe write keep their own tests.
   End-to-end integration tests on the real adapters and a recorded VS Code
   file are added in a separate commit (plan commit 90).
4. The ADR is approved and the refactor is done, with the constraint that
   `connect continue|copilot` behave identically.
