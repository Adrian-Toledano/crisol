"""`crisol bench eval report`: a table of the eval CSV, read only.

It shows the latest run of each model, preset, think switch and suite with
the pass count, the rate and its 95 percent range, each preset beside its
base model. It never writes.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console, JustifyMethod
from rich.table import Table

from crisol.application.evals.report import (
    SMALL_RUN_ITEMS,
    EvalReportRow,
    build_eval_report,
)
from crisol.application.evals.results_csv import (
    EvalCsvError,
    read_eval_results,
)
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.bench_report import (
    MISSING,
    longest_word,
    number,
    think_text,
)
from crisol.entrypoints.cli.common import SuiteChoice, exit_with_error
from crisol.entrypoints.cli.completion import complete_model

SMALL_MARK = "*"
OVERLAP_MARK = "~"


@dataclass(frozen=True, slots=True)
class Column:
    """
    One column of the eval table.

    :ivar str title: The header.
    :ivar Callable[[EvalReportRow], str] cell: Formats the cell of a row.
    :ivar bool numeric: Right-aligned, and never cut or folded.
    :ivar bool wide: Shown only with `--wide`.
    """

    title: str
    cell: Callable[[EvalReportRow], str]
    numeric: bool = False
    wide: bool = False


COLUMNS = (
    Column("model", lambda row: row.model),
    Column("preset", lambda row: row.preset or MISSING),
    Column("suite", lambda row: row.suite),
    Column("think", lambda row: think_text(row.think)),
    Column("mode", lambda row: row.mode or MISSING),
    Column("passed", lambda row: passed_text(row), numeric=True),
    Column("rate", lambda row: f"{row.rate.rate:.0%}", numeric=True),
    Column("95% range", lambda row: range_text(row), numeric=True),
    Column("vs base pts", lambda row: delta_text(row), numeric=True),
    Column(
        "avg tokens",
        lambda row: number(row.mean_tokens, ".0f"),
        numeric=True,
    ),
    Column("build", lambda row: row.server_build or MISSING, wide=True),
    Column("date", lambda row: row.at.strftime("%Y-%m-%d"), wide=True),
)


def report_command(
    csv: Annotated[
        Path | None,
        typer.Option(
            "--csv",
            help="Read this eval CSV instead of the one in the settings.",
        ),
    ] = None,
    model: Annotated[
        list[str] | None,
        typer.Option(
            "--model",
            "-m",
            help="Only this base model or `base:preset` id; repeat for "
            "several.",
            autocompletion=complete_model,
        ),
    ] = None,
    suite: Annotated[
        list[SuiteChoice] | None,
        typer.Option("--suite", help="Only this suite; repeat for several."),
    ] = None,
    show_all: Annotated[
        bool,
        typer.Option(
            "--all",
            help="List every run, not only the latest of each combination.",
        ),
    ] = False,
    wide: Annotated[
        bool,
        typer.Option(
            "--wide",
            help="Also show the build and the date (needs a wide terminal).",
        ),
    ] = False,
) -> None:
    """
    Print the eval table: pass counts with ranges by model and preset.

    :param Path | None csv: The CSV to read, or None for the settings.
    :param list[str] | None model: Models to keep, or None for all.
    :param list[SuiteChoice] | None suite: Suites to keep, or None for all.
    :param bool show_all: Whether to list every run.
    :param bool wide: Whether to add the build and date columns.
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
        print_message(
            console,
            f"no eval results in {path}. Run `crisol "
            "bench eval` to create some.",
        )
        return
    models = tuple(model or ())
    suites = tuple(s.value for s in suite or ())
    rows = build_eval_report(results, models, suites, show_all)
    if not rows:
        print_message(console, f"no eval results match the filters in {path}.")
        return
    console.print(make_table(rows, wide))
    print_notes(console, rows)


def print_message(console: Console, message: str) -> None:
    """
    Print one line without wrapping or markup.

    :param Console console: Where output goes.
    :param str message: The text.
    :returns: Nothing.
    :rtype: None
    """
    console.print(message, markup=False, highlight=False, soft_wrap=True)


def make_table(rows: Sequence[EvalReportRow], wide: bool = False) -> Table:
    """
    Build the rich table.

    Every column except the model has a fixed width, that of its longest
    cell or header word, so only the header lines wrap and no cell is cut.
    The model column takes what is left and its id folds onto the next
    line when the terminal is too narrow, instead of ending in an
    ellipsis.

    :param Sequence[EvalReportRow] rows: The report rows.
    :param bool wide: Whether to include the `wide` columns.
    :returns: The table.
    :rtype: Table
    """
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 0))
    columns = shown_columns(wide)
    texts = [[column.cell(row) for column in columns] for row in rows]
    for position, column in enumerate(columns):
        widest = max(len(line[position]) for line in texts)
        keep = max(widest, longest_word(column.title))
        justify: JustifyMethod = "right" if column.numeric else "left"
        table.add_column(
            column.title,
            justify=justify,
            overflow="fold",
            width=None if position == 0 else keep,
        )
    for line in texts:
        table.add_row(*line)
    return table


def shown_columns(wide: bool) -> tuple[Column, ...]:
    """
    Pick the columns to show.

    :param bool wide: Whether to include the `wide` columns.
    :returns: The columns, in table order.
    :rtype: tuple[Column, ...]
    """
    return tuple(column for column in COLUMNS if wide or not column.wide)


def passed_text(row: EvalReportRow) -> str:
    """
    Write the pass count, marked when the run is small.

    :param EvalReportRow row: The row.
    :returns: `passes/n`, followed by `*` when n is below the limit.
    :rtype: str
    """
    mark = SMALL_MARK if row.small else ""
    return f"{row.rate.passes}/{row.rate.n}{mark}"


def range_text(row: EvalReportRow) -> str:
    """
    Write the 95 percent range in whole percent.

    :param EvalReportRow row: The row.
    :returns: Text such as `23-42%`.
    :rtype: str
    """
    return f"{row.rate.low * 100:.0f}-{row.rate.high * 100:.0f}%"


def delta_text(row: EvalReportRow) -> str:
    """
    Write the difference to the base run, marked when the ranges overlap.

    :param EvalReportRow row: The row.
    :returns: Signed points such as `+6.0`, followed by `~` when the
        ranges overlap, or "-" when there is no base run to compare with.
    :rtype: str
    """
    if row.delta_points is None:
        return MISSING
    mark = OVERLAP_MARK if row.overlaps else ""
    return f"{row.delta_points:+.1f}{mark}"


def print_notes(console: Console, rows: Sequence[EvalReportRow]) -> None:
    """
    Print the footnotes that explain the markers and the dashes.

    :param Console console: Where output goes.
    :param Sequence[EvalReportRow] rows: The report rows.
    :returns: Nothing.
    :rtype: None
    """
    notes = [
        "passed is items passed out of items scored; 95% range is the "
        "Wilson score range of the pass rate. '-' means unknown or not "
        "shown.",
        "vs base pts: pass rate minus the base model's newest run of the "
        "same suite and think switch, in percentage points. The two runs "
        "are not paired item by item.",
    ]
    if any(row.small for row in rows):
        notes.append(
            f"{SMALL_MARK} fewer than {SMALL_RUN_ITEMS} items: the range "
            "is wide, do not rank close results."
        )
    if any(row.overlaps for row in rows):
        notes.append(
            f"{OVERLAP_MARK} the ranges overlap, so the difference may be "
            "noise. `crisol bench eval compare` compares the same items "
            "one by one and can tell."
        )
    for note in notes:
        print_message(console, note)
