"""`crisol runtime status|unload|recover`: see and free the models.

There is no `restart`: llama-swap reloads its config by itself (ADR-0028).

The file is ordered constants, then functions.
"""

import sys
from typing import Annotated

import typer

from crisol.application.runtime_control import (
    RuntimeCommandError,
    run_status,
    run_unload,
)
from crisol.application.runtime_recover import recover
from crisol.bootstrap.runtime import (
    build_recover_tools,
    build_runtime_tools,
)
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError, ProviderError
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model
from crisol.entrypoints.cli.help_texts import RECOVER_HELP, RUNTIME_HELP

CONFIRM_QUESTION = "Unload every model and recreate the llama-swap container?"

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


@runtime_app.command(name="recover", help=RECOVER_HELP)
def recover_command(
    yes: Annotated[
        bool,
        typer.Option("--yes", "-y", help="Do not ask first."),
    ] = False,
) -> None:
    """
    Unload every model and recreate the llama-swap container.

    :param bool yes: Skip the question.
    :returns: Nothing. Says what was done; when the user declines it says
        nothing was changed. With no terminal and no `--yes`, or on a
        settings, runtime or docker problem, writes a message to standard
        error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    if not agreed(yes):
        return
    try:
        tools = build_recover_tools(load_settings())
        text = recover(tools)
    except (ConfigError, ProviderError, RuntimeCommandError) as error:
        exit_with_error(str(error))
    typer.echo(text)


def agreed(yes: bool) -> bool:
    """
    Ask before changing anything, unless `--yes` was given.

    :param bool yes: Skip the question.
    :returns: True to go on; False when the user declined, after saying
        nothing was changed.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but standard
        input is not a terminal.
    """
    if yes:
        return True
    if not stdin_is_tty():
        exit_with_error(
            "this would ask before unloading every model and recreating "
            "the llama-swap container, but there is no terminal; add "
            "--yes to do it anyway."
        )
    if typer.confirm(CONFIRM_QUESTION, default=False):
        return True
    typer.echo("nothing was changed")
    return False


def stdin_is_tty() -> bool:
    """
    Tell whether standard input is a terminal.

    :returns: True when somebody can answer a question.
    :rtype: bool
    """
    return sys.stdin.isatty()
