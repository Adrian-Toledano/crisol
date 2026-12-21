"""Root of the `crisol` command line. Subcommands are registered here.

The command groups are registered lazily (see `lazy.py`); only `version`
lives here. The file is ordered constants, then functions.
"""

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
def root() -> None:
    """
    Crisol: a local LLM platform over llama.cpp.

    Declaring a callback keeps `version` a named subcommand even while it
    is the only one.

    :returns: Nothing.
    :rtype: None
    """


@app.command()
def version() -> None:
    """
    Print the installed version of crisol.

    :returns: Nothing. Writes "crisol <version>" to standard output.
    :rtype: None
    """
    typer.echo(f"crisol {crisol.__version__}")


summarize_help(app)
