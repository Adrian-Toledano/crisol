"""Root of the `crisol` command line. Subcommands are registered here.

The command groups are registered lazily (see `lazy.py`); only `version`
lives here. The file is ordered constants, then functions.
"""

from typing import Annotated

import typer

import crisol
from crisol.entrypoints.cli.common import summarize_help
from crisol.entrypoints.cli.lazy import LazyGroup

app = typer.Typer(
    name="crisol",
    help="Crisol: a local LLM platform over llama.cpp.",
    no_args_is_help=True,
    cls=LazyGroup,
)


@app.callback()
def root(
    show_version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=lambda value: print_version(value),
            is_eager=True,
            help="Print the installed version and exit.",
        ),
    ] = False,
) -> None:
    """
    Crisol: a local LLM platform over llama.cpp.

    Declaring a callback keeps `version` a named subcommand even while it
    is the only one.

    :param bool show_version: Set by `--version`; handled by its callback.
    :returns: Nothing.
    :rtype: None
    """


def print_version(value: bool) -> None:
    """
    Print the version and stop when `--version` was given.

    :param bool value: Whether `--version` was passed.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: Always when `value` is true, to stop the command.
    """
    if value:
        version()
        raise typer.Exit()


@app.command()
def version() -> None:
    """
    Print the installed version of crisol.

    :returns: Nothing. Writes "crisol <version>" to standard output.
    :rtype: None
    """
    typer.echo(f"crisol {crisol.__version__}")


summarize_help(app)
