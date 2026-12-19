"""`crisol bench report`: a table of the bench CSV, read only.

It shows the latest run of each model, preset, fingerprint, think switch
and case, with each preset beside its base model. It never writes.

The file is ordered constants, functions.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console, JustifyMethod
from rich.table import Table

from crisol.application.bench.report import (
    LONG_PROMPT_CASES,
    NOISY_SPREAD_PCT,
    ReportRow,
    build_report,
)
from crisol.application.bench.results_csv import BenchCsvError, read_results
from crisol.config.settings import ConfigError, load_settings
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.completion import complete_model

NOISY_MARK = "*"
MISSING = "-"
COLUMN_TITLES = (
    "model",
    "preset",
    "case",
    "think",
    "gen tok/s",
    "spread %",
    "vs base %",
    "prompt tok/s",
    "prompt eval s",
    "first token s",
    "load s",
    "VRAM MiB",
    "base MiB",
    "vs base MiB",
    "runs",
    "build",
    "date",
    "fingerprint",
)
NUMBER_COLUMNS = range(4, 15)


def report_command(
    csv: Annotated[
        Path | None,
        typer.Option(
            "--csv",
            help="Read this bench CSV instead of the one in the settings.",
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
    show_all: Annotated[
        bool,
        typer.Option(
            "--all",
            help="List every run, not only the latest of each combination.",
        ),
    ] = False,
) -> None:
    """
    Print the bench table: speed and VRAM by model, preset and case.

    :param Path | None csv: The CSV to read, or None for the settings.
    :param list[str] | None model: Models to keep, or None for all.
    :param bool show_all: Whether to list every run.
    :returns: Nothing. Prints the table; a missing or empty file prints a
        hint and exits with code 0. On a settings or CSV problem writes a
        message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the CSV cannot be read.
    """
    try:
        path = csv or load_settings().bench_csv
        results = read_results(path)
    except (ConfigError, BenchCsvError, OSError) as error:
        exit_with_error(str(error))
    console = Console()
    rows = build_report(results, model or (), show_all)
    if not rows:
        print_empty(console, path)
        return
    console.print(make_table(rows))
    print_notes(console, rows)


def print_empty(console: Console, path: Path) -> None:
    """
    Say there is nothing to show and how to get something.

    :param Console console: Where output goes.
    :param Path path: The file that was read.
    :returns: Nothing.
    :rtype: None
    """
    message = f"no bench results in {path}. Run `crisol bench` to create some."
    console.print(message, markup=False, highlight=False, soft_wrap=True)


def make_table(rows: Sequence[ReportRow]) -> Table:
    """
    Build the rich table.

    :param Sequence[ReportRow] rows: The report rows.
    :returns: The table.
    :rtype: Table
    """
    table = Table(box=None, pad_edge=False)
    for position, title in enumerate(COLUMN_TITLES):
        justify: JustifyMethod = (
            "right" if position in NUMBER_COLUMNS else "left"
        )
        table.add_column(title, justify=justify, no_wrap=True)
    for row in rows:
        table.add_row(*cells(row))
    return table


def cells(row: ReportRow) -> list[str]:
    """
    Format one row as text cells, with "-" for unknown values.

    :param ReportRow row: The row.
    :returns: One text per column of `COLUMN_TITLES`.
    :rtype: list[str]
    """
    mark = NOISY_MARK if row.noisy else ""
    return [
        row.model,
        row.preset,
        row.case,
        think_text(row.think),
        number(row.gen_tps, ".1f") + mark,
        number(row.gen_spread_pct, ".1f"),
        number(row.gen_delta_pct, "+.1f", "%"),
        number(row.prompt_tps, ".1f"),
        number(row.prompt_eval_s, ".2f"),
        number(row.wall_ttft_s, ".2f"),
        number(row.load_s, ".1f"),
        number(row.vram_mb, "d"),
        number(row.vram_baseline_mb, "d"),
        number(row.vram_delta_mb, "+d"),
        str(row.repeats),
        row.server_build or MISSING,
        row.at.strftime("%Y-%m-%d"),
        row.fingerprint,
    ]


def number(value: float | int | None, spec: str, suffix: str = "") -> str:
    """
    Format a number, or "-" when it is unknown.

    :param float | int | None value: The number.
    :param str spec: A format specification such as ".1f".
    :param str suffix: Text added after a known number.
    :returns: The text.
    :rtype: str
    """
    return MISSING if value is None else format(value, spec) + suffix


def think_text(think: bool | None) -> str:
    """
    Write the think switch.

    :param bool | None think: The switch.
    :returns: "on", "off" or "-".
    :rtype: str
    """
    if think is None:
        return MISSING
    return "on" if think else "off"


def print_notes(console: Console, rows: Sequence[ReportRow]) -> None:
    """
    Print the footnotes that explain the markers and the dashes.

    :param Console console: Where output goes.
    :param Sequence[ReportRow] rows: The report rows.
    :returns: Nothing.
    :rtype: None
    """
    notes = [
        "prompt tok/s is shown only for the "
        f"{', '.join(LONG_PROMPT_CASES)} case (a long prompt); a short "
        "prompt gives a meaningless speed. '-' means unknown or not shown.",
        "vs base: change against the base model's newest run of the same "
        "case and think switch, not later than the row.",
    ]
    if any(row.noisy for row in rows):
        notes.append(
            f"{NOISY_MARK} noisy: one repeat, or a spread above "
            f"{NOISY_SPREAD_PCT:.0f}%; do not trust small differences."
        )
    for note in notes:
        console.print(note, markup=False, highlight=False, soft_wrap=True)
