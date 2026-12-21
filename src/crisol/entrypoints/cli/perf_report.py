"""`crisol perf report`: one table per group, median and range, read only.

The command function takes the perf tools and the console. The `perf`
group (integration) builds the tools and wraps this function in a Typer
command. It writes `docs/perf-baseline.md` only when told.

Reports give numbers and the ratio to a baseline, never a verdict.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.table import Table

from crisol.application.perf.report import probe_label
from crisol.domain.perf import PROBE_GROUPS, PerfSummary
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.perf_run import PerfToolError
from crisol.entrypoints.cli.tune_run import say

MISSING = "-"
HEADERS = (
    "probe",
    "n",
    "min s",
    "median s",
    "max s",
    "rss MiB",
    "vram MiB",
    "status",
    "vs baseline",
)


@dataclass(frozen=True, slots=True)
class PerfReportTools:
    """
    What `perf report` needs from the application layer.

    :ivar Callable[[str | None], tuple[PerfSummary, ...]] read: The
        summaries of the run tagged with this git sha, or of the latest
        run when None. Empty when there are none.
    :ivar Callable[[], Path] write_doc: Write `docs/perf-baseline.md` and
        return its path.
    """

    read: Callable[[str | None], tuple[PerfSummary, ...]]
    write_doc: Callable[[], Path]


def report_command(
    console: Console,
    tools: PerfReportTools,
    groups: tuple[str, ...] = (),
    *,
    sha: str | None = None,
    baseline: str | None = None,
    write_doc: bool = False,
) -> None:
    """
    Print one table per group.

    :param Console console: Where output goes.
    :param PerfReportTools tools: The perf tools.
    :param tuple[str, ...] groups: The groups to show; empty means all.
    :param str | None sha: The run to print, or None for the latest.
    :param str | None baseline: The git sha whose medians the ratio
        column divides by, or None for no ratio.
    :param bool write_doc: Also write `docs/perf-baseline.md`.
    :returns: Nothing. Prints the tables, and the path when it wrote.
    :rtype: None
    :raises typer.Exit: With code 1 on an unknown group or a
        `PerfToolError`.
    """
    check_groups(groups)
    try:
        rows = tools.read(sha)
        base = {} if baseline is None else medians(tools.read(baseline))
        path = tools.write_doc() if write_doc else None
    except PerfToolError as error:
        exit_with_error(str(error))
    print_groups(console, rows, groups or PROBE_GROUPS, base)
    if path is not None:
        say(console, f"wrote {path}")


def check_groups(groups: tuple[str, ...]) -> None:
    """
    Refuse a name that is not a probe group.

    :param tuple[str, ...] groups: The groups asked for.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on an unknown group.
    """
    for group in groups:
        if group not in PROBE_GROUPS:
            exit_with_error(f"unknown group {group}; use {PROBE_GROUPS}")


def medians(rows: tuple[PerfSummary, ...]) -> dict[str, float]:
    """
    Index the medians of a run by probe name.

    :param tuple[PerfSummary, ...] rows: The summaries.
    :returns: The median in seconds of each probe.
    :rtype: dict[str, float]
    """
    return {row.probe: row.median_s for row in rows}


def print_groups(
    console: Console,
    rows: tuple[PerfSummary, ...],
    groups: tuple[str, ...],
    base: dict[str, float],
) -> None:
    """
    Print the table of each group that has rows.

    :param Console console: Where output goes.
    :param tuple[PerfSummary, ...] rows: The summaries to show.
    :param tuple[str, ...] groups: The groups to show, in this order.
    :param dict[str, float] base: The baseline medians by probe.
    :returns: Nothing. Without any row it says how to make some.
    :rtype: None
    """
    shown = [row for row in rows if row.group in groups]
    if not shown:
        say(console, "no rows to show; run `crisol perf run` first")
        return
    for group in groups:
        members = [row for row in shown if row.group == group]
        if members:
            print_group(console, group, members, base)


def print_group(
    console: Console,
    group: str,
    members: list[PerfSummary],
    base: dict[str, float],
) -> None:
    """
    Print one group: its name and a table, the largest median first.

    :param Console console: Where output goes.
    :param str group: The group name.
    :param list[PerfSummary] members: The group's summaries.
    :param dict[str, float] base: The baseline medians by probe.
    :returns: Nothing.
    :rtype: None
    """
    say(console, "")
    say(console, group)
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 2))
    for position, header in enumerate(HEADERS):
        table.add_column(
            header, justify="left" if position in (0, 7) else "right"
        )
    ordered = sorted(members, key=lambda row: row.median_s, reverse=True)
    for row in ordered:
        table.add_row(*row_cells(row, base))
    console.print(table)


def row_cells(row: PerfSummary, base: dict[str, float]) -> tuple[str, ...]:
    """
    Write the cells of one row.

    :param PerfSummary row: The summary.
    :param dict[str, float] base: The baseline medians by probe.
    :returns: The probe, n, min, median, max, memory, status and ratio;
        a figure that was not measured is a dash.
    :rtype: tuple[str, ...]
    """
    return (
        probe_label(row.probe, row.median_s),
        str(row.n),
        f"{row.min_s:g}",
        f"{row.median_s:g}",
        f"{row.max_s:g}",
        MISSING if row.rss_peak_mb is None else f"{row.rss_peak_mb:g}",
        MISSING if row.vram_mb is None else str(row.vram_mb),
        row.status,
        ratio_text(row.median_s, base.get(row.probe)),
    )


def ratio_text(median: float, baseline: float | None) -> str:
    """
    Write the ratio of a median to its baseline.

    :param float median: The median in seconds.
    :param float | None baseline: The baseline median, or None.
    :returns: Text such as "x2.00", or a dash without a usable baseline.
    :rtype: str
    """
    if not baseline:
        return MISSING
    return f"x{median / baseline:.2f}"
