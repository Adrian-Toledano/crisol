"""`crisol connect`: settings that connect other programs.

`continue` prints a Continue (VS Code) `config.yaml` for the local models
to standard output and nothing else, so it can be redirected or piped.
`copilot` prints the Copilot Chat JSON fragment to standard output and
where to paste it to standard error. Both read `models.yaml` and write no
file.

The file is ordered constants, then functions.
"""

import importlib.metadata
from collections.abc import Callable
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
PACKAGE_NAME = "crisol-ai"
UNKNOWN_VERSION = "0.0.0"
NOT_FOUND_HINT = "run 'crisol model list' to see the ids"
INVALID_HINT = (
    "add a model with 'crisol model add', or give each one a context "
    "length with 'crisol model set <id> --ctx-size N'"
)

Renderer = Callable[[tuple[EditorEntry, ...], str, str], str]

FAKE_REGISTRY_HINT = (
    "'connect' reads config/models.yaml: set CRISOL_REGISTRY=yaml (or "
    "'registry: yaml' in the settings file)"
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
    text = rendered(tuple(model or ()), presets, continue_renderer())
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
    text = rendered(tuple(model or ()), presets, render_copilot_config)
    typer.echo(text, nl=False)
    typer.echo(copilot_instructions(), nl=False, err=True)


def continue_renderer() -> Renderer:
    """
    Build the Continue renderer with Crisol's version filled in.

    :returns: A renderer of entries, the server URL and a key.
    :rtype: Renderer
    """
    version = package_version()

    def render(
        entries: tuple[EditorEntry, ...], base_url: str, api_key: str
    ) -> str:
        return render_continue_config(entries, base_url, api_key, version)

    return render


def package_version() -> str:
    """
    Read the installed Crisol version.

    :returns: The package version, or "0.0.0" when it is not installed.
    :rtype: str
    """
    try:
        return importlib.metadata.version(PACKAGE_NAME)
    except importlib.metadata.PackageNotFoundError:
        return UNKNOWN_VERSION


def rendered(
    models: tuple[str, ...], include_presets: bool, render: Renderer
) -> str:
    """
    Load the settings, build the entries and render them, or exit 1.

    :param tuple[str, ...] models: Names to keep; empty keeps all.
    :param bool include_presets: Whether to list presets.
    :param Renderer render: Turns entries, the server URL and a key into
        text.
    :returns: The document text.
    :rtype: str
    :raises typer.Exit: With code 1 on a bad setting, an unknown model, an
        empty registry or a model without a context length.
    """
    settings: Settings | None = None
    try:
        settings = load_settings()
        source = build_editor_source(settings)
        entries = build_entries(source, models, include_presets)
        return render(entries, settings.base_url, DUMMY_API_KEY)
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
