"""`crisol perf compare`: two runs side by side, read only.

The command function takes the perf tools and the console. The `perf`
group (integration) builds the tools and wraps this function in a Typer
command. The tools decide whether a probe changed (only when the ranges
of the two runs do not overlap); the command prints what they say.

The output gives numbers and the ratio, never a verdict.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass

from rich.console import Console
from rich.table import Table

from crisol.application.perf.report import probe_label
from crisol.domain.perf import PROBE_GROUPS, PerfSummary
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.perf_run import PerfToolError
from crisol.entrypoints.cli.tune_run import say

MISSING = "-"
HEADERS = ("probe", "before", "after", "ratio", "")
LEFT_COLUMNS = (0, 4)


@dataclass(frozen=True, slots=True)
class ProbeChange:
    """
    One probe in two runs.

    :ivar str probe: The probe name.
    :ivar str group: The probe group, one of `PROBE_GROUPS`.
    :ivar PerfSummary | None before: The first run, or None when the
        probe is not in it.
    :ivar PerfSummary | None after: The second run, or None when the
        probe is not in it.
    :ivar bool changed: True only when both runs have the probe and
        their min-to-max ranges do not overlap.
    :ivar bool comparable: False when both runs have the probe but one
        has no range to compare (a row that is not ok, one run or a
        range of zero width).
    """

    probe: str
    group: str
    before: PerfSummary | None
    after: PerfSummary | None
    changed: bool
    comparable: bool = True


@dataclass(frozen=True, slots=True)
class PerfCompareTools:
    """
    What `perf compare` needs from the application layer.

    :ivar Callable[[str, str], tuple[ProbeChange, ...]] compare: The
        probes of the runs tagged with the first and the second git sha,
        one `ProbeChange` per probe found in either run.
    """

    compare: Callable[[str, str], tuple[ProbeChange, ...]]


def compare_command(
    console: Console,
    tools: PerfCompareTools,
    before: str,
    after: str,
    groups: tuple[str, ...] = (),
) -> None:
    """
    Print the probes of two runs and which of them changed.

    :param Console console: Where output goes.
    :param PerfCompareTools tools: The perf tools.
    :param str before: The git sha of the first run.
    :param str after: The git sha of the second run.
    :param tuple[str, ...] groups: The groups to show; empty means all.
    :returns: Nothing. Prints one table per group and a closing count.
    :rtype: None
    :raises typer.Exit: With code 1 on an unknown group or a
        `PerfToolError`.
    """
    for group in groups:
        if group not in PROBE_GROUPS:
            exit_with_error(f"unknown group {group}; use {PROBE_GROUPS}")
    try:
        changes = tools.compare(before, after)
    except PerfToolError as error:
        exit_with_error(str(error))
    say(console, f"Comparing {before} (before) with {after} (after).")
    shown = [c for c in changes if c.group in (groups or PROBE_GROUPS)]
    if not shown:
        say(console, f"no rows to compare for {before} and {after}")
        return
    for group in groups or PROBE_GROUPS:
        members = [c for c in shown if c.group == group]
        if members:
            print_group(console, group, members, (before, after))
    changed = sum(1 for c in shown if c.changed)
    say(console, "")
    say(console, f"{changed} of {len(shown)} probes changed")


def print_group(
    console: Console,
    group: str,
    members: list[ProbeChange],
    shas: tuple[str, str],
) -> None:
    """
    Print one group: its name and a table.

    :param Console console: Where output goes.
    :param str group: The group name.
    :param list[ProbeChange] members: The group's probes.
    :param tuple[str, str] shas: The two git shas, before then after.
    :returns: Nothing.
    :rtype: None
    """
    say(console, "")
    say(console, group)
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 2))
    for position, header in enumerate(HEADERS):
        table.add_column(
            header, justify="left" if position in LEFT_COLUMNS else "right"
        )
    for change in members:
        table.add_row(*change_cells(change, shas))
    console.print(table)


def change_cells(
    change: ProbeChange, shas: tuple[str, str]
) -> tuple[str, ...]:
    """
    Write the cells of one probe.

    :param ProbeChange change: The probe in the two runs.
    :param tuple[str, str] shas: The two git shas, before then after.
    :returns: The probe, the two figures, the ratio and the verdict.
    :rtype: tuple[str, ...]
    """
    before, after = change.before, change.after
    return (
        probe_label(change.probe),
        figure_text(before),
        figure_text(after),
        ratio_text(before, after),
        verdict_text(change, shas),
    )


def figure_text(summary: PerfSummary | None) -> str:
    """
    Write the median and the range of one run of a probe.

    :param PerfSummary | None summary: The summary, or None.
    :returns: Text such as "0.5 (0.4 to 0.6)", or a dash.
    :rtype: str
    """
    if summary is None:
        return MISSING
    return f"{summary.median_s:g} ({summary.min_s:g} to {summary.max_s:g})"


def ratio_text(before: PerfSummary | None, after: PerfSummary | None) -> str:
    """
    Write the ratio of the second median to the first.

    :param PerfSummary | None before: The first run.
    :param PerfSummary | None after: The second run.
    :returns: Text such as "x2.00", or a dash when a run is missing or
        the first median is zero.
    :rtype: str
    """
    if before is None or after is None or not before.median_s:
        return MISSING
    return f"x{after.median_s / before.median_s:.2f}"


def verdict_text(change: ProbeChange, shas: tuple[str, str]) -> str:
    """
    Say whether the probe changed, in words that carry no judgement.

    :param ProbeChange change: The probe in the two runs.
    :param tuple[str, str] shas: The two git shas, before then after.
    :returns: "changed" when the ranges do not overlap, "within the
        range" when they do, "not comparable" when a run has no range, or
        which run lacks the probe.
    :rtype: str
    """
    if change.after is None:
        return f"only in {shas[0]}"
    if change.before is None:
        return f"only in {shas[1]}"
    if not change.comparable:
        return "not comparable"
    return "changed" if change.changed else "within the range"
