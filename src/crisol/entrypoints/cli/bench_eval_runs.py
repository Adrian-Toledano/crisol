"""`crisol bench eval runs`: the runs in the eval CSV, read only.

One line per run: its id, rows, models, suites, mode and date. The ids it
prints are the ones `crisol bench eval remove-run` takes.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from crisol.application.evals.results_csv import (
    EvalCsvError,
    read_eval_results,
)
from crisol.application.evals.run_list import RunSummary, summarize_runs
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.bench_report import MISSING, render_table
from crisol.entrypoints.cli.common import exit_with_error, say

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
