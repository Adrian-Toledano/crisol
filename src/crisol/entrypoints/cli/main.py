"""Root of the `crisol` command line. Subcommands are registered here.

The file is ordered constants, then functions.
"""

import typer

import crisol
from crisol.entrypoints.cli.bench import BENCH_HELP, bench_app
from crisol.entrypoints.cli.chat import CHAT_HELP, chat_command
from crisol.entrypoints.cli.common import summarize_help
from crisol.entrypoints.cli.connect import CONNECT_HELP, connect_app
from crisol.entrypoints.cli.doctor import DOCTOR_HELP, doctor_command
from crisol.entrypoints.cli.model import MODEL_HELP, model_app
from crisol.entrypoints.cli.perf import PERF_HELP, perf_app
from crisol.entrypoints.cli.runtime import RUNTIME_HELP, runtime_app
from crisol.entrypoints.cli.tune import TUNE_HELP, tune_app
from crisol.entrypoints.cli.ui import UI_HELP, ui_app

app = typer.Typer(
    name="crisol",
    help="Crisol: a local LLM platform over llama.cpp.",
    no_args_is_help=True,
)

app.add_typer(bench_app, name="bench", help=BENCH_HELP)
app.command(name="chat", help=CHAT_HELP)(chat_command)
app.command(name="doctor", help=DOCTOR_HELP)(doctor_command)
app.add_typer(connect_app, name="connect", help=CONNECT_HELP)
app.add_typer(model_app, name="model", help=MODEL_HELP)
app.add_typer(perf_app, name="perf", help=PERF_HELP)
app.add_typer(runtime_app, name="runtime", help=RUNTIME_HELP)
app.add_typer(tune_app, name="tune", help=TUNE_HELP)
app.add_typer(ui_app, name="ui", help=UI_HELP)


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
