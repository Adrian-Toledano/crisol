"""`crisol connect`: settings that connect other programs.

`continue` prints a Continue (VS Code) `config.yaml` for the local models
to standard output and nothing else, so it can be redirected or piped; with
`--write` it merges the models into the Continue config file instead, after
a backup. `copilot` prints the Copilot Chat JSON group to standard output
and where to paste it to standard error; with `--write` it merges the group
into VS Code's `chatLanguageModels.json` through a backup, a checked temp
file and an atomic swap. Both read `models.yaml`, and both warn on
standard error when no listed model has a window big enough for agent mode.
`env` prints `export` lines (base URL, key placeholder, default model) and
the model ids as comments, for any OpenAI-compatible client.

The file is ordered constants, then functions.
"""

import os
import sys
from pathlib import Path
from typing import Annotated

import typer

import crisol
from crisol.application.agent_context import (
    AGENT_HINT,
    agent_context_gap,
    describe_gap,
)
from crisol.application.connect_env import env_text
from crisol.application.copilot_instructions import copilot_instructions
from crisol.application.editor_entries import EditorSource, editor_entries
from crisol.application.model_names import resolve_runtime_id
from crisol.bootstrap.models import build_editor_source, build_editors
from crisol.config.settings import Settings, load_settings
from crisol.domain.editors import EditorEntry, VsCodeEdition
from crisol.domain.errors import ConfigError, ModelNotFound
from crisol.domain.ports import EditorIntegration
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model
from crisol.entrypoints.cli.editor_write import write_editor_config
from crisol.entrypoints.cli.help_texts import CONNECT_HELP

CONTINUE_HELP = (
    "Print a Continue config.yaml for the local models (VS Code). Nothing "
    "is written unless you pass --write: redirect or paste it. With --write "
    "the models are merged into ~/.continue/config.yaml (or --path): your "
    "other keys and models stay, models whose name already exists are "
    "skipped (--yes replaces them), and the old file is saved first as "
    "config.yaml.bak-<time>. Rewriting the file drops its YAML comments; the "
    "backup keeps them."
)
WRITE_HELP = (
    "Merge the models into the Continue config file instead of printing "
    "them. A backup of an existing file is made first."
)
PATH_HELP = (
    "With --write: the Continue config file to create or merge into. "
    "Default: ~/.continue/config.yaml."
)
YES_HELP = (
    "With --write: replace models whose name already exists in the file "
    "instead of skipping them."
)
COPILOT_HELP = (
    "Print a Copilot Chat chatLanguageModels.json group for the local "
    "models (VS Code). The JSON goes to standard output; where to paste it "
    "goes to standard error. Nothing is written unless you pass --write. "
    "With --write the group is merged into VS Code's "
    "chatLanguageModels.json (see --editor and --path): other groups stay, "
    "models whose id already exists are skipped (--yes replaces them), "
    "empty placeholder models are dropped, and an existing file is saved "
    "first as chatLanguageModels.json.bak-<time>. The new file is checked "
    "before it replaces the old one; on any failure the old file stays. A "
    "file with comments or that is not a JSON array is refused. VS Code "
    "profiles are not detected: use --path."
)
COPILOT_WRITE_HELP = (
    "Merge the group into VS Code's chatLanguageModels.json instead of "
    "printing it. A backup of an existing file is made first."
)
COPILOT_PATH_HELP = (
    "With --write: the chatLanguageModels.json to create or merge into. "
    "Overrides --editor. Use it for a named VS Code profile "
    "(User/profiles/<id>/)."
)
COPILOT_YES_HELP = (
    "With --write: replace models whose id already exists in the file "
    "instead of skipping them."
)
ENV_HELP = (
    "Print shell 'export' lines for any OpenAI-compatible client: "
    "OPENAI_BASE_URL (the 'base_url' setting), OPENAI_API_KEY (the "
    "placeholder 'unused': the endpoint needs no key) and OPENAI_MODEL (the "
    "'default_model' setting), then the model ids as comments. Use it as "
    'eval "$(crisol connect env)". Nothing is written to any file.'
)
EDITOR_HELP = (
    "With --write: which VS Code build's user folder to use: code, "
    "insiders or vscodium."
)
MODEL_HELP = (
    "Keep only this model (alias, runtime id or base:preset). Repeat for "
    "several. Without it, every model is listed."
)
PRESETS_HELP = "Also list each model's presets, after the model."
CONTINUE_EDITOR = "continue"
COPILOT_EDITOR = "copilot"
CONTINUE_SKIP_LABEL = "skipped (name exists; --yes replaces)"
COPILOT_SKIP_LABEL = "skipped (id exists; --yes replaces)"
NOT_FOUND_HINT = "run 'crisol model list' to see the ids"
INVALID_HINT = (
    "add a model with 'crisol model add', or give each one a context "
    "length with 'crisol model set <id> --ctx-size N'"
)

FAKE_REGISTRY_HINT = (
    "'connect' reads config/models.yaml: set CRISOL_REGISTRY=yaml (or "
    "'registry: yaml' in the settings file)"
)

connect_app = typer.Typer(no_args_is_help=True, help=CONNECT_HELP)

ModelOption = Annotated[
    list[str] | None,
    typer.Option(
        "--model", "-m", help=MODEL_HELP, autocompletion=complete_model
    ),
]
PresetsOption = Annotated[bool, typer.Option("--presets", help=PRESETS_HELP)]
WriteOption = Annotated[bool, typer.Option("--write", help=WRITE_HELP)]
PathOption = Annotated[
    Path | None, typer.Option("--path", dir_okay=False, help=PATH_HELP)
]
YesOption = Annotated[bool, typer.Option("--yes", help=YES_HELP)]
CopilotWriteOption = Annotated[
    bool, typer.Option("--write", help=COPILOT_WRITE_HELP)
]
CopilotPathOption = Annotated[
    Path | None,
    typer.Option("--path", dir_okay=False, help=COPILOT_PATH_HELP),
]
CopilotYesOption = Annotated[
    bool, typer.Option("--yes", help=COPILOT_YES_HELP)
]
EditorOption = Annotated[
    VsCodeEdition, typer.Option("--editor", help=EDITOR_HELP)
]


@connect_app.command(name="continue", help=CONTINUE_HELP)
def continue_command(
    model: ModelOption = None,
    presets: PresetsOption = False,
    write: WriteOption = False,
    path: PathOption = None,
    yes: YesOption = False,
) -> None:
    """
    Print the Continue config for the local models, or merge it into a file.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :param bool write: Whether to merge into the config file.
    :param Path | None path: The file for `write`; None means the default.
    :param bool yes: Whether `write` replaces same-name models.
    :returns: Nothing. Prints the YAML text to standard output, or with
        `write` a summary of the names added, skipped and replaced and the
        backup path; on a problem writes a message to standard error.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry, a model without a context length or an existing
        file that cannot be merged.
    """
    editor = build_editors()[CONTINUE_EDITOR]
    text, entries = rendered(tuple(model or ()), presets, editor)
    if not write:
        typer.echo(text, nl=False)
        warn_agent_context(entries)
        return
    target = default_path(editor, VsCodeEdition.CODE, path)
    summary = write_editor_config(
        editor, target, text, yes, CONTINUE_SKIP_LABEL
    )
    typer.echo(summary, nl=False)
    warn_agent_context(entries)


@connect_app.command(name="copilot", help=COPILOT_HELP)
def copilot_command(
    model: ModelOption = None,
    presets: PresetsOption = False,
    write: CopilotWriteOption = False,
    path: CopilotPathOption = None,
    yes: CopilotYesOption = False,
    editor: EditorOption = VsCodeEdition.CODE,
) -> None:
    """
    Print the Copilot Chat group for the local models, or merge it.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :param bool write: Whether to merge into chatLanguageModels.json.
    :param Path | None path: The file for `write`; None means the default
        of `editor`.
    :param bool yes: Whether `write` replaces same-id models.
    :param VsCodeEdition editor: The VS Code build, for the default path.
    :returns: Nothing. Prints the JSON to standard output and the paste
        instructions to standard error; with `write` a summary of the names
        added, skipped and replaced and the backup path instead; on a
        problem writes a message and a hint to standard error only.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry, a model without a context length or an existing
        file that cannot be merged.
    """
    adapter = build_editors()[COPILOT_EDITOR]
    text, entries = rendered(tuple(model or ()), presets, adapter)
    if not write:
        typer.echo(text, nl=False)
        typer.echo(copilot_instructions(), nl=False, err=True)
        warn_agent_context(entries)
        return
    target = default_path(adapter, editor, path)
    summary = write_editor_config(
        adapter, target, text, yes, COPILOT_SKIP_LABEL
    )
    typer.echo(summary, nl=False)
    warn_agent_context(entries)


@connect_app.command(name="env", help=ENV_HELP)
def env_command(
    model: ModelOption = None, presets: PresetsOption = False
) -> None:
    """
    Print the environment variables an OpenAI-compatible client needs.

    :param list[str] | None model: Names to list; None lists all.
    :param bool presets: Whether to list presets.
    :returns: Nothing. Prints the shell text to standard output; on a
        problem writes a message to standard error only.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model
        (also the default model) or an empty registry.
    """
    typer.echo(environment(tuple(model or ()), presets), nl=False)


def environment(models: tuple[str, ...], include_presets: bool) -> str:
    """
    Load the settings and the registry and build the text, or exit 1.

    :param tuple[str, ...] models: Names to list; empty lists all.
    :param bool include_presets: Whether to list presets.
    :returns: The shell text.
    :rtype: str
    :raises typer.Exit: With code 1 on a bad setting, an unknown model
        or an empty registry.
    """
    settings: Settings | None = None
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        default = resolve_runtime_id(source.registry, settings.default_model)
        entries = build_entries(source, models, include_presets)
        ids = tuple(entry.model_id for entry in entries)
        return env_text(settings.base_url, default, ids)
    except ModelNotFound as error:
        exit_with_error(f"unknown model: {error.model}; {NOT_FOUND_HINT}")
    except ValueError as error:
        exit_with_error(f"{error}; {invalid_hint(settings)}")
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))


def warn_agent_context(entries: tuple[EditorEntry, ...]) -> None:
    """
    Warn on standard error when no listed model fits agent mode.

    Uses the decision the doctor check uses. Standard output is never
    touched, so the printed document stays clean.

    :param tuple[EditorEntry, ...] entries: The entries that were listed.
    :returns: Nothing. Writes one line to standard error, or nothing.
    :rtype: None
    """
    gap = agent_context_gap(entries)
    if gap is not None:
        typer.echo(f"warning: {describe_gap(gap)}. {AGENT_HINT}", err=True)


def default_path(
    editor: EditorIntegration, edition: VsCodeEdition, path: Path | None
) -> Path:
    """
    Pick the file to write: the given one, or the editor's default.

    :param EditorIntegration editor: The adapter that knows the default.
    :param VsCodeEdition edition: The VS Code build, for the default.
    :param Path | None path: The `--path` value, if any.
    :returns: The path with `~` expanded.
    :rtype: Path
    """
    if path is not None:
        return path.expanduser()
    return editor.locate(edition, sys.platform, os.environ, Path.home())


def rendered(
    models: tuple[str, ...], include_presets: bool, editor: EditorIntegration
) -> tuple[str, tuple[EditorEntry, ...]]:
    """
    Load the settings, build the entries and render them, or exit 1.

    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :param EditorIntegration editor: The adapter that renders them.
    :returns: The document text and the entries it was rendered from.
    :rtype: tuple[str, tuple[EditorEntry, ...]]
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry or a model without a context length.
    """
    settings: Settings | None = None
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        entries = build_entries(source, models, include_presets)
        text = editor.render(entries, settings.base_url, crisol.__version__)
        return text, entries
    except ModelNotFound as error:
        exit_with_error(f"unknown model: {error.model}; {NOT_FOUND_HINT}")
    except ValueError as error:
        exit_with_error(f"{error}; {invalid_hint(settings)}")
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))


def invalid_hint(settings: Settings | None) -> str:
    """
    Pick the hint for a registry that cannot give entries.

    :param Settings | None settings: The loaded settings, if any.
    :returns: How to switch to the yaml registry when it is not in use,
        else how to add a model or a context length.
    :rtype: str
    """
    if settings is not None and settings.registry != "yaml":
        return FAKE_REGISTRY_HINT
    return INVALID_HINT


def build_entries(
    source: EditorSource, models: tuple[str, ...], include_presets: bool
) -> tuple[EditorEntry, ...]:
    """
    Pick the entries both commands render.

    :param EditorSource source: The registry and shared settings.
    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :returns: The entries, in output order.
    :rtype: tuple[EditorEntry, ...]
    :raises ModelNotFound: If a name is unknown.
    :raises ValueError: If the registry is empty or a model has no context
        length.
    """
    return editor_entries(
        source.registry, source.shared, models, include_presets
    )
