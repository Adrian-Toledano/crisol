"""`crisol bench eval runs` lists the runs in the eval CSV, read only.

One line per run: its id, rows, models, suites, mode and date. The ids it
prints are the ones `crisol bench eval remove-run` takes. That command
shows what the run holds, asks, and then removes its rows.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from crisol.application.evals.remove_run import remove_run
from crisol.application.evals.results_csv import (
    EvalCsvError,
    read_eval_results,
)
from crisol.application.evals.run_list import RunSummary, summarize_runs
from crisol.bootstrap.container import build_container
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.bench_report import MISSING, render_table
from crisol.entrypoints.cli.common import (
    ask_user,
    exit_with_error,
    say,
    stdin_is_tty,
)

CSV_OPTION_HELP = "Read this eval CSV instead of the one in the settings."


@dataclass(frozen=True, slots=True)
class RunColumn:
    """
    One column of the runs table.

    :ivar str title: The header.
    :ivar bool numeric: Right-aligned, and never cut or folded.
    """

    title: str
    numeric: bool = False


RUN_COLUMNS = (
    RunColumn("run id"),
    RunColumn("rows", numeric=True),
    RunColumn("models"),
    RunColumn("suites"),
    RunColumn("mode"),
    RunColumn("date"),
)


def runs_command(
    csv: Annotated[
        Path | None,
        typer.Option("--csv", help=CSV_OPTION_HELP),
    ] = None,
) -> None:
    """
    Print one line per run of the eval CSV.

    :param Path | None csv: The CSV to read, or None for the settings.
    :returns: Nothing. Prints the table; a missing or empty file prints a
        hint and exits with code 0. On a settings or CSV problem writes a
        message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the CSV cannot be read.
    """
    try:
        path = csv or load_settings().eval_csv
        results = read_eval_results(path)
    except (ConfigError, EvalCsvError, OSError) as error:
        exit_with_error(str(error))
    console = Console()
    if not results:
        say(
            console,
            f"no eval results in {path}. Run `crisol bench eval` to "
            "create some.",
        )
        return
    console.print(make_table(summarize_runs(results)))


def remove_run_command(
    run_id: Annotated[
        str,
        typer.Argument(help="The run id, as `bench eval runs` lists it."),
    ],
    csv: Annotated[
        Path | None,
        typer.Option("--csv", help=CSV_OPTION_HELP),
    ] = None,
    yes: Annotated[
        bool,
        typer.Option("--yes", "-y", help="Do not ask first."),
    ] = False,
) -> None:
    """
    Remove every row of one run from the eval CSV, after asking.

    :param str run_id: The run to remove.
    :param Path | None csv: The CSV to change, or None for the settings.
    :param bool yes: Skip the question.
    :returns: Nothing. Shows the run, asks, then says how many rows were
        removed; when the user declines it says nothing was changed. With
        no terminal and no `--yes`, an unknown run id, or a settings or
        CSV problem, writes a message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    try:
        settings = load_settings()
        path = csv or settings.eval_csv
        summary = find_summary(path, run_id)
        console = Console()
        say(console, describe(summary))
        if not agreed(yes):
            return
        write_file = build_container(settings).write_file
        removed = remove_run(path, run_id, write_file)
    except (ConfigError, EvalCsvError, OSError) as error:
        exit_with_error(str(error))
    say(console, f"removed {removed} rows of run {run_id} from {path}")


def find_summary(path: Path, run_id: str) -> RunSummary:
    """
    Find the run in the file.

    :param Path path: The eval CSV.
    :param str run_id: The run id.
    :returns: The run's summary.
    :rtype: RunSummary
    :raises EvalCsvError: If the file is missing or unreadable, or holds
        no such run.
    :raises OSError: If the file cannot be read.
    """
    if not path.exists():
        raise EvalCsvError(f"{path}: no such eval CSV file")
    for summary in summarize_runs(read_eval_results(path)):
        if summary.run_id == run_id:
            return summary
    raise EvalCsvError(
        f"{path}: no run {run_id!r}; `crisol bench eval runs` lists them"
    )


def describe(summary: RunSummary) -> str:
    """
    Say what removing the run would take away.

    :param RunSummary summary: The run.
    :returns: One line with the rows, models, suites and mode.
    :rtype: str
    """
    cells = summary_cells(summary)
    return (
        f"run {summary.run_id}: {summary.rows} rows, models {cells[2]}, "
        f"suites {cells[3]}, mode {cells[4]}"
    )


def agreed(yes: bool) -> bool:
    """
    Ask before removing, unless `--yes` was given.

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
            "this would ask before removing the run, but there is no "
            "terminal; add --yes to do it anyway."
        )
    if ask_user("Remove these rows from the eval CSV?"):
        return True
    typer.echo("nothing was changed")
    return False


def make_table(summaries: tuple[RunSummary, ...]) -> Table:
    """
    Build the table of runs.

    :param tuple[RunSummary, ...] summaries: The runs.
    :returns: The table.
    :rtype: Table
    """
    texts = [summary_cells(summary) for summary in summaries]
    return render_table(RUN_COLUMNS, texts)


def summary_cells(summary: RunSummary) -> list[str]:
    """
    Format one run as the cells of a table line.

    :param RunSummary summary: The run.
    :returns: The cells, in the order of `RUN_COLUMNS`.
    :rtype: list[str]
    """
    return [
        summary.run_id,
        str(summary.rows),
        ", ".join(summary.models),
        ", ".join(summary.suites),
        ", ".join(summary.modes) or MISSING,
        summary.at.strftime("%Y-%m-%d %H:%M"),
    ]
