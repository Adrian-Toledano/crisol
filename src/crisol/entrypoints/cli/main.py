"""Root of the `crisol` command line. Subcommands are registered here.

The file is ordered constants, then functions.
"""

import typer

import crisol

app = typer.Typer(
    name="crisol",
    help="Crisol: a local LLM platform over llama.cpp.",
    no_args_is_help=True,
    add_completion=False,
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
