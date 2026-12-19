"""`crisol connect`: settings that connect other programs.

`continue` prints a Continue (VS Code) `config.yaml` for the local models
to standard output and nothing else, so it can be redirected or piped.
`copilot` prints the Copilot Chat JSON fragment to standard output and
where to paste it to standard error. Both read `models.yaml` and write no
file.

The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

from crisol.application.continue_config import render_continue_config
from crisol.application.copilot_config import (
    copilot_instructions,
    render_copilot_config,
)
from crisol.application.editor_entries import (
    EditorEntry,
    EditorSource,
    editor_entries,
)
from crisol.bootstrap import build_editor_source
from crisol.config.settings import ConfigError, Settings, load_settings
from crisol.domain.errors import ModelNotFound
from crisol.entrypoints.cli.common import exit_with_error

CONNECT_HELP = (
    "Print the settings that connect other programs to the local models."
)
CONTINUE_HELP = (
    "Print a Continue config.yaml for the local models (VS Code). Nothing "
    "is written: redirect or paste it."
)
COPILOT_HELP = (
    "Print a Copilot Chat chatLanguageModels.json fragment for the local "
    "models (VS Code). The JSON goes to standard output; where to paste it "
    "goes to standard error. Nothing is written."
)
MODEL_HELP = (
    "Keep only this model (alias, runtime id or base:preset). Repeat for "
    "several. Without it, every model is listed."
)
PRESETS_HELP = "Also list each model's presets, after the model."
DUMMY_API_KEY = "unused"
NOT_FOUND_HINT = "run 'crisol model list' to see the ids"
INVALID_HINT = (
    "add a model with 'crisol model add', or give each one a context "
    "length with 'crisol model set <id> --ctx-size N'"
)

connect_app = typer.Typer(no_args_is_help=True, help=CONNECT_HELP)

ModelOption = Annotated[
    list[str] | None,
    typer.Option("--model", "-m", help=MODEL_HELP),
]
PresetsOption = Annotated[bool, typer.Option("--presets", help=PRESETS_HELP)]


@connect_app.command(name="continue", help=CONTINUE_HELP)
def continue_command(
    model: ModelOption = None, presets: PresetsOption = False
) -> None:
    """
    Print the Continue config for the local models.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :returns: Nothing. Prints the YAML text to standard output; on a
        problem writes a message and a hint to standard error.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry or a model without a context length.
    """
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        text = render_text(settings, source, tuple(model or ()), presets)
    except ModelNotFound as error:
        exit_with_error(f"unknown model: {error.model}; {NOT_FOUND_HINT}")
    except ValueError as error:
        exit_with_error(f"{error}; {INVALID_HINT}")
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))
    typer.echo(text, nl=False)


@connect_app.command(name="copilot", help=COPILOT_HELP)
def copilot_command(
    model: ModelOption = None, presets: PresetsOption = False
) -> None:
    """
    Print the Copilot Chat fragment for the local models.

    :param list[str] | None model: Names to keep; None keeps all.
    :param bool presets: Whether to list presets.
    :returns: Nothing. Prints the JSON to standard output and the paste
        instructions to standard error; on a problem writes a message and a
        hint to standard error only.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry or a model without a context length.
    """
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        entries = build_entries(source, tuple(model or ()), presets)
        text = render_copilot_config(entries, settings.base_url, DUMMY_API_KEY)
    except ModelNotFound as error:
        exit_with_error(f"unknown model: {error.model}; {NOT_FOUND_HINT}")
    except ValueError as error:
        exit_with_error(f"{error}; {INVALID_HINT}")
    except (ConfigError, OSError) as error:
        exit_with_error(str(error))
    typer.echo(text, nl=False)
    typer.echo(copilot_instructions(), nl=False, err=True)


def render_text(
    settings: Settings,
    source: EditorSource,
    models: tuple[str, ...],
    include_presets: bool,
) -> str:
    """
    Build the entries and render them as a Continue document.

    :param Settings settings: Supplies the server URL.
    :param EditorSource source: The registry and shared settings.
    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :returns: The document text.
    :rtype: str
    :raises ModelNotFound: If a name is unknown.
    :raises ValueError: If the registry is empty or a model has no context
        length.
    """
    entries = build_entries(source, models, include_presets)
    return render_continue_config(entries, settings.base_url, DUMMY_API_KEY)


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
