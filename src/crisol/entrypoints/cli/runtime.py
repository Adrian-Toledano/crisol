"""`crisol runtime status|unload`: see and free the loaded models.

There is no `restart`: llama-swap reloads its config by itself (ADR-0028).

The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

from crisol.application.runtime_control import (
    RuntimeCommandError,
    run_status,
    run_unload,
)
from crisol.bootstrap import build_runtime_tools
from crisol.config.settings import ConfigError, load_settings
from crisol.domain.errors import ProviderError
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model

RUNTIME_HELP = "Show and unload the models llama-swap has loaded."

runtime_app = typer.Typer(no_args_is_help=True, help=RUNTIME_HELP)


@runtime_app.command(name="status")
def status_command() -> None:
    """
    Show the loaded models, their state and ttl, and the GPU memory.

    :returns: Nothing. Prints the status; when llama-swap cannot be
        reached writes a message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a settings or runtime error.
    """
    try:
        tools = build_runtime_tools(load_settings())
        text = run_status(tools)
    except (ConfigError, ProviderError) as error:
        exit_with_error(str(error))
    typer.echo(text)


@runtime_app.command(name="unload")
def unload_command(
    model: Annotated[
        str | None,
        typer.Argument(
            help="The id of the model to unload.",
            autocompletion=complete_model,
        ),
    ] = None,
    everything: Annotated[
        bool,
        typer.Option("--all", help="Unload every loaded model."),
    ] = False,
) -> None:
    """
    Unload one model, or every model with `--all`.

    :param str | None model: The id to unload.
    :param bool everything: Unload every model.
    :returns: Nothing. Says what was unloaded; on a problem, or when
        neither an id nor `--all` is given, writes a message to standard
        error, unloads nothing and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a usage, settings or runtime error.
    """
    try:
        tools = build_runtime_tools(load_settings())
        text = run_unload(tools.runtime, model, everything)
    except (ConfigError, ProviderError, RuntimeCommandError) as error:
        exit_with_error(str(error))
    typer.echo(text)
