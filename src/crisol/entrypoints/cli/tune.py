"""`crisol tune`: find the best server settings by designed experiments.

Seven subcommands, each a thin wrapper: it builds the console and the
tools (a settings problem ends with a message and exit code 1) and calls
the plain function of its own module. Nothing here knows how a run is
done (ADR-0035).

The file is ordered constants, then functions.
"""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from crisol.application.tuning.tools import TuneTools
from crisol.bootstrap import build_tune_tools
from crisol.config.settings import ConfigError, load_settings
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.tune_apply import apply_command
from crisol.entrypoints.cli.tune_choose import choose_command
from crisol.entrypoints.cli.tune_confirm import confirm_command
from crisol.entrypoints.cli.tune_noise import noise_command
from crisol.entrypoints.cli.tune_plan import show_plan
from crisol.entrypoints.cli.tune_report import report_command
from crisol.entrypoints.cli.tune_run import run_command

TUNE_HELP = (
    "Tune a model's server settings with designed experiments: plan, "
    "measure, choose, confirm, apply."
)
FILE_HELP = "The experiment file (see config/tune/ctx-kv-batch.yaml)."

tune_app = typer.Typer(no_args_is_help=True, help=TUNE_HELP)

FileArgument = Annotated[Path, typer.Argument(help=FILE_HELP)]
YesOption = Annotated[
    bool,
    typer.Option(
        "--yes", help="Do not ask first (needed without a terminal)."
    ),
]


def load_tools() -> TuneTools:
    """
    Build the tune tools from the settings.

    :returns: The tools.
    :rtype: TuneTools
    :raises typer.Exit: With code 1 when the settings are invalid.
    """
    try:
        return build_tune_tools(load_settings())
    except ConfigError as error:
        exit_with_error(str(error))


@tune_app.command(name="plan")
def plan_cli(file: FileArgument) -> None:
    """
    Show the design of an experiment file; run nothing.

    :param Path file: The experiment file.
    :returns: Nothing. Prints the design; on a problem writes a message to
        standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    show_plan(load_tools(), file)


@tune_app.command(name="noise")
def noise_cli(file: FileArgument, yes: YesOption = False) -> None:
    """
    Run the baseline several times and show how much it varies.

    :param Path file: The experiment file.
    :param bool yes: Skip the question.
    :returns: Nothing. Prints the spread of each response.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    noise_command(Console(), load_tools(), file, yes=yes)


@tune_app.command(name="run")
def run_cli(
    file: FileArgument,
    yes: YesOption = False,
    block: Annotated[
        int | None,
        typer.Option("--block", min=1, help="The block to run."),
    ] = None,
    max_minutes: Annotated[
        float | None,
        typer.Option(
            "--max-minutes",
            min=0.1,
            help="Start no new run after this many minutes.",
        ),
    ] = None,
) -> None:
    """
    Run one block of the experiment, resuming where it stopped.

    :param Path file: The experiment file.
    :param bool yes: Skip the question.
    :param int | None block: The block, or None for the next one.
    :param float | None max_minutes: The time budget, or None.
    :returns: Nothing. Prints one line per run.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    run_command(
        Console(),
        load_tools(),
        file,
        yes=yes,
        block=block,
        max_minutes=max_minutes,
    )


@tune_app.command(name="report")
def report_cli(file: FileArgument) -> None:
    """
    Show the effects, interactions, curvature and residuals; read only.

    :param Path file: The experiment file.
    :returns: Nothing. Prints the analysis of each response.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    report_command(load_tools(), file, Console())


@tune_app.command(name="choose")
def choose_cli(file: FileArgument) -> None:
    """
    Show the best point, the limits and the Pareto listing; writes nothing.

    :param Path file: The experiment file.
    :returns: Nothing. Prints the conclusion.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    choose_command(load_tools(), file, Console())


@tune_app.command(name="confirm")
def confirm_cli(file: FileArgument, yes: YesOption = False) -> None:
    """
    Run the best point and the baseline, then the quality guard.

    :param Path file: The experiment file.
    :param bool yes: Skip the question.
    :returns: Nothing. Prints the verdict; exits with code 1 when the
        confirmation did not pass.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem or a failed check.
    """
    confirm_command(load_tools(), file, yes)


@tune_app.command(name="apply")
def apply_cli(
    file: FileArgument,
    name: Annotated[
        str,
        typer.Option("--name", help="The new preset name; never `tune`."),
    ],
    yes: YesOption = False,
) -> None:
    """
    Write the preset a passing confirmation backs; never overwrites.

    :param Path file: The experiment file.
    :param str name: The new preset name.
    :param bool yes: Skip the question.
    :returns: Nothing. Prints the preset and where the evidence is.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    apply_command(load_tools(), file, name, yes)
