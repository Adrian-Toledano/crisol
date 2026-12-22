"""`crisol bench report`: a table of the bench CSV, read only.

It shows the latest run of each model, preset, fingerprint, think switch
and case, with each preset beside its base model. It never writes.

The file is ordered constants, functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Protocol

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
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.common import exit_with_error, say
from crisol.entrypoints.cli.completion import complete_model

NOISY_MARK = "*"
MISSING = "-"


class Titled(Protocol):
    """
    What `render_table` needs of a column.

    :ivar str title: The header text.
    :ivar bool numeric: Whether the cells are right-aligned.
    """

    @property
    def title(self) -> str:
        """
        :returns: The header text.
        :rtype: str
        """
        ...

    @property
    def numeric(self) -> bool:
        """
        :returns: True when the cells are right-aligned.
        :rtype: bool
        """
        ...


@dataclass(frozen=True, slots=True)
class Column:
    """
    One column of the report table.

    :ivar str title: The header.
    :ivar Callable[[ReportRow], str] cell: Formats the cell of a row.
    :ivar bool numeric: Right-aligned, and never cut or folded.
    :ivar bool wide: Shown only with `--wide`.
    """

    title: str
    cell: Callable[[ReportRow], str]
    numeric: bool = False
    wide: bool = False


COLUMNS = (
    Column("model", lambda row: row.model),
    Column("preset", lambda row: row.preset),
    Column("case", lambda row: row.case),
    Column("think", lambda row: think_text(row.think)),
    Column("gen tok/s", lambda row: gen_text(row), numeric=True),
    Column(
        "spread %",
        lambda row: number(row.gen_spread_pct, ".1f"),
        numeric=True,
        wide=True,
    ),
    Column(
        "vs base %",
        lambda row: number(row.gen_delta_pct, "+.1f", "%"),
        numeric=True,
    ),
    Column(
        "prompt tok/s",
        lambda row: number(row.prompt_tps, ".1f"),
        numeric=True,
    ),
    Column(
        "prompt eval s",
        lambda row: number(row.prompt_eval_s, ".2f"),
        numeric=True,
    ),
    Column(
        "first token s",
        lambda row: number(row.wall_ttft_s, ".2f"),
        numeric=True,
    ),
    Column("load s", lambda row: number(row.load_s, ".1f"), numeric=True),
    Column("VRAM MiB", lambda row: number(row.vram_mb, "d"), numeric=True),
    Column(
        "base MiB",
        lambda row: number(row.vram_baseline_mb, "d"),
        numeric=True,
        wide=True,
    ),
    Column(
        "vs base MiB",
        lambda row: number(row.vram_delta_mb, "+d"),
        numeric=True,
    ),
    Column("runs", lambda row: str(row.repeats), numeric=True),
    Column("build", lambda row: row.server_build or MISSING, wide=True),
    Column("date", lambda row: row.at.strftime("%Y-%m-%d"), wide=True),
    Column("fingerprint", lambda row: row.fingerprint, wide=True),
)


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
    wide: Annotated[
        bool,
        typer.Option(
            "--wide",
            help="Also show the date, fingerprint, build, spread and "
            "baseline VRAM columns (needs a wide terminal).",
        ),
    ] = False,
) -> None:
    """
    Print the bench table: speed and VRAM by model, preset and case.

    :param Path | None csv: The CSV to read, or None for the settings.
    :param list[str] | None model: Models to keep, or None for all.
    :param bool show_all: Whether to list every run.
    :param bool wide: Whether to add the identity and detail columns.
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
    console.print(make_table(rows, wide))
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
    say(console, message)


def make_table(rows: Sequence[ReportRow], wide: bool = False) -> Table:
    """
    Build the rich table.

    :param Sequence[ReportRow] rows: The report rows.
    :param bool wide: Whether to include the `wide` columns.
    :returns: The table.
    :rtype: Table
    """
    texts = [cells(row, wide) for row in rows]
    return render_table(shown_columns(wide), texts)


def render_table(
    columns: Sequence[Titled], texts: Sequence[Sequence[str]]
) -> Table:
    """
    Build a rich table from columns and the text of each row.

    Every column except the first has a fixed width, that of its longest
    cell or header word, so only the header lines wrap and no cell is cut.
    The first column (the model) takes what is left and its id folds onto
    the next line when the terminal is too narrow, instead of ending in an
    ellipsis.

    :param Sequence[Titled] columns: The columns to show, in order.
    :param Sequence[Sequence[str]] texts: One list of cells per row.
    :returns: The table.
    :rtype: Table
    """
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 0))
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


def longest_word(title: str) -> int:
    """
    Measure the longest word of a header, the narrowest it can wrap to.

    :param str title: The header.
    :returns: The length of its longest word.
    :rtype: int
    """
    return max(len(word) for word in title.split())


def shown_columns(wide: bool) -> tuple[Column, ...]:
    """
    Pick the columns to show.

    :param bool wide: Whether to include the `wide` columns.
    :returns: The columns, in table order.
    :rtype: tuple[Column, ...]
    """
    return tuple(column for column in COLUMNS if wide or not column.wide)


def cells(row: ReportRow, wide: bool = False) -> list[str]:
    """
    Format one row as text cells, with "-" for unknown values.

    :param ReportRow row: The row.
    :param bool wide: Whether to include the `wide` columns.
    :returns: One text per shown column.
    :rtype: list[str]
    """
    return [column.cell(row) for column in shown_columns(wide)]


def gen_text(row: ReportRow) -> str:
    """
    Format the generation speed, marked when the row is noisy.

    :param ReportRow row: The row.
    :returns: The speed, followed by `*` for a noisy row.
    :rtype: str
    """
    mark = NOISY_MARK if row.noisy else ""
    return number(row.gen_tps, ".1f") + mark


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
            f"{NOISY_MARK} noisy: one repeat (rows from before v0.6 were "
            f"single runs), or a spread above {NOISY_SPREAD_PCT:.0f}%; "
            "do not trust small differences."
        )
    for note in notes:
        say(console, note)
