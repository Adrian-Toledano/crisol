"""Tests for `crisol perf compare`, driven with hand-made fake tools.

The tools return canned comparisons, so the tests check what the command
prints and which options it passes on, not how ranges are compared.

The file is ordered constants, classes, functions, then tests.
"""

from io import StringIO

import pytest
import typer
from rich.console import Console

from crisol.domain.perf import PROBE_GROUPS, PerfSummary
from crisol.entrypoints.cli import perf_compare
from crisol.entrypoints.cli.perf_compare import PerfCompareTools, ProbeChange
from crisol.entrypoints.cli.perf_run import PerfToolError


def make_summary(
    probe: str, group: str, low: float, median: float, high: float
) -> PerfSummary:
    """
    Build the summary of one probe.

    :param str probe: The probe name.
    :param str group: The group.
    :param float low: The fastest run in seconds.
    :param float median: The median in seconds.
    :param float high: The slowest run in seconds.
    :returns: The summary, n 5.
    :rtype: PerfSummary
    """
    return PerfSummary(probe, group, 5, 1, low, median, high)


HELP_BEFORE = make_summary("cli.help", "cli", 0.4, 0.5, 0.6)
HELP_AFTER = make_summary("cli.help", "cli", 0.9, 1.0, 1.1)
DOCTOR_BEFORE = make_summary("cli.doctor", "cli", 1.8, 2.0, 2.4)
DOCTOR_AFTER = make_summary("cli.doctor", "cli", 1.9, 2.1, 2.5)
LOAD_BEFORE = make_summary("stack.load", "stack", 7.0, 8.0, 9.0)
CHANGES = (
    ProbeChange("cli.help", "cli", HELP_BEFORE, HELP_AFTER, True),
    ProbeChange("cli.doctor", "cli", DOCTOR_BEFORE, DOCTOR_AFTER, False),
    ProbeChange("stack.load", "stack", LOAD_BEFORE, None, False),
    ProbeChange("cli.new", "cli", None, DOCTOR_AFTER, False),
)


def make_tools(
    calls: list[tuple[str, str]],
    changes: tuple[ProbeChange, ...] = CHANGES,
) -> PerfCompareTools:
    """
    Build tools that return canned changes.

    :param list[tuple[str, str]] calls: Collects the shas asked for.
    :param tuple[ProbeChange, ...] changes: What the comparison returns.
    :returns: The tools.
    :rtype: PerfCompareTools
    """

    def compare(before: str, after: str) -> tuple[ProbeChange, ...]:
        calls.append((before, after))
        return changes

    return PerfCompareTools(compare)


def compare_it(
    tools: PerfCompareTools,
    groups: tuple[str, ...] = (),
) -> list[str]:
    """
    Run the command and return the lines it printed.

    :param PerfCompareTools tools: The tools.
    :param tuple[str, ...] groups: The groups asked for.
    :returns: The console lines.
    :rtype: list[str]
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_compare.compare_command(console, tools, "aaa", "bbb", groups)
    return buffer.getvalue().splitlines()


def row_of(lines: list[str], probe: str) -> str:
    """
    Find the line of one probe.

    :param list[str] lines: The console lines.
    :param str probe: The probe name.
    :returns: The first line that names the probe.
    :rtype: str
    """
    return next(line for line in lines if probe in line)


def test_the_two_shas_reach_the_tools_in_order() -> None:
    """
    Check which run is "before" and which is "after".

    :returns: None; a pass means the tools got the first sha as before.
    :rtype: None
    """
    calls: list[tuple[str, str]] = []
    compare_it(make_tools(calls))
    assert calls == [("aaa", "bbb")]


def test_the_heading_names_both_shas() -> None:
    """
    Check the line that opens the output.

    :returns: None; a pass means both shas are in the first line.
    :rtype: None
    """
    first = compare_it(make_tools([]))[0]
    assert "aaa" in first
    assert "bbb" in first


def test_a_row_shows_both_medians_ranges_and_the_ratio() -> None:
    """
    Check the figures of a changed probe.

    :returns: None; a pass means before and after medians with their
        ranges and the ratio after over before are on the line.
    :rtype: None
    """
    row = row_of(compare_it(make_tools([])), "cli.help")
    assert "0.5 (0.4 to 0.6)" in row
    assert "1 (0.9 to 1.1)" in row
    assert "x2.00" in row


def test_only_non_overlapping_ranges_are_marked_changed() -> None:
    """
    Check the words for a change and for noise.

    :returns: None; a pass means the changed probe says "changed" and the
        overlapping one says "within the range", whatever its ratio.
    :rtype: None
    """
    lines = compare_it(make_tools([]))
    assert "changed" in row_of(lines, "cli.help")
    assert "within the range" in row_of(lines, "cli.doctor")
    assert "changed" not in row_of(lines, "cli.doctor")


def test_a_probe_without_a_range_says_not_comparable() -> None:
    """
    Check the words for a probe that has no range to compare.

    :returns: None; a pass means the line says "not comparable" and never
        "changed" or "within the range".
    :rtype: None
    """
    flat = make_summary("cli.imports", "cli", 1.0, 1.0, 1.0)
    other = make_summary("cli.imports", "cli", 2.0, 2.0, 2.0)
    change = ProbeChange("cli.imports", "cli", flat, other, False, False)
    lines = compare_it(make_tools([], (change,)))
    text = row_of(lines, "cli.imports")
    assert "not comparable" in text
    assert "within the range" not in text
    assert "changed" not in text


def test_a_probe_in_one_run_only_is_named() -> None:
    """
    Check probes that exist in only one of the runs.

    :returns: None; a pass means each says which run lacks it, with a
        dash for the missing figures and no ratio.
    :rtype: None
    """
    lines = compare_it(make_tools([]))
    assert "only in aaa" in row_of(lines, "stack.load")
    assert "only in bbb" in row_of(lines, "cli.new")
    assert "x" not in row_of(lines, "stack.load")
    assert "x" not in row_of(lines, "cli.new")


def test_the_ratio_is_a_dash_when_the_first_median_is_zero() -> None:
    """
    Check that a zero first median never divides.

    :returns: None; a pass means the ratio column is a dash and no
        "x" ratio is written.
    :rtype: None
    """
    zero = make_summary("cli.zero", "cli", 0.0, 0.0, 0.0)
    after = make_summary("cli.zero", "cli", 1.0, 1.0, 1.0)
    change = ProbeChange("cli.zero", "cli", zero, after, False, False)
    lines = compare_it(make_tools([], (change,)))
    assert " - " in row_of(lines, "cli.zero")
    assert "x1" not in row_of(lines, "cli.zero")


def test_the_output_never_judges() -> None:
    """
    Check the rule that reports give numbers, not verdicts.

    :returns: None; a pass means "slow", "fast", "better" and "worse" are
        not in the text.
    :rtype: None
    """
    text = "\n".join(compare_it(make_tools([]))).lower()
    for word in ("slow", "fast", "better", "worse"):
        assert word not in text


def test_the_groups_option_limits_the_output() -> None:
    """
    Check that `--group` hides the other groups.

    :returns: None; a pass means only the stack group is printed.
    :rtype: None
    """
    text = "\n".join(compare_it(make_tools([]), groups=("stack",)))
    assert "stack.load" in text
    assert "cli.help" not in text


def test_the_summary_counts_the_changes() -> None:
    """
    Check the closing line.

    :returns: None; a pass means it counts 1 changed probe of 4.
    :rtype: None
    """
    assert compare_it(make_tools([]))[-1] == "1 of 4 probes changed"


def test_no_common_rows_says_so() -> None:
    """
    Check a comparison with nothing in it.

    :returns: None; a pass means the text says there are no rows for
        those shas.
    :rtype: None
    """
    lines = compare_it(make_tools([], changes=()))
    assert any("no rows" in line for line in lines)


def test_an_unknown_group_is_an_error() -> None:
    """
    Check that a name that is not a group stops the command.

    :returns: None; a pass means exit code 1 and the tools were not used.
    :rtype: None
    """
    calls: list[tuple[str, str]] = []
    with pytest.raises(typer.Exit) as raised:
        compare_it(make_tools(calls), groups=("nope",))
    assert raised.value.exit_code == 1
    assert calls == []


def test_a_tool_error_is_a_short_message() -> None:
    """
    Check that a failing comparison ends with exit code 1.

    :returns: None; a pass means `PerfToolError` became `typer.Exit(1)`.
    :rtype: None
    """

    def broken(before: str, after: str) -> tuple[ProbeChange, ...]:
        del before, after
        raise PerfToolError("no rows for abc1234")

    with pytest.raises(typer.Exit) as raised:
        compare_it(PerfCompareTools(broken))
    assert raised.value.exit_code == 1


def test_the_speed_probe_names_its_unit() -> None:
    """
    :returns: None. A pass means the speed row says its figures are
        seconds per token.
    :rtype: None
    """
    speed = make_summary("stack.tokens_per_s", "stack", 0.02, 0.025, 0.03)
    change = ProbeChange("stack.tokens_per_s", "stack", speed, speed, False)
    lines = compare_it(make_tools([], (change,)))
    assert "(s per token)" in row_of(lines, "stack.tokens_per_s")


def test_the_whole_output_is_laid_out_exactly() -> None:
    """
    :returns: None. A pass means the heading, each group name, the
        aligned tables (the probe to the left, the rest to the right),
        the four verdict words and the count are written as shown, one
        blank line before each group and before the count.
    :rtype: None
    """
    flat = make_summary("cli.flat", "cli", 1.0, 1.0, 1.0)
    changes = (
        *CHANGES,
        ProbeChange("cli.flat", "cli", flat, flat, False, False),
    )
    lines = [line.rstrip() for line in compare_it(make_tools([], changes))]
    assert lines == [
        "Comparing aaa (before) with bbb (after).",
        "",
        "cli",
        "probe                  before              after   ratio",
        "cli.help     0.5 (0.4 to 0.6)     1 (0.9 to 1.1)   x2.00   changed",
        "cli.doctor     2 (1.8 to 2.4)   2.1 (1.9 to 2.5)   x1.05"
        "   within the range",
        "cli.new                     -   2.1 (1.9 to 2.5)       -"
        "   only in bbb",
        "cli.flat           1 (1 to 1)         1 (1 to 1)   x1.00"
        "   not comparable",
        "",
        "stack",
        "probe            before   after   ratio",
        "stack.load   8 (7 to 9)       -       -   only in aaa",
        "",
        "1 of 5 probes changed",
    ]


def test_the_error_texts_of_compare(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means an unknown group lists the choices and a
        tool failure prints its own message.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        compare_it(make_tools([]), groups=("nope",))
    assert capsys.readouterr().err == (
        f"error: unknown group nope; use {PROBE_GROUPS}\n"
    )

    def broken(before: str, after: str) -> tuple[ProbeChange, ...]:
        del before, after
        raise PerfToolError("no rows for abc1234")

    with pytest.raises(typer.Exit):
        compare_it(PerfCompareTools(broken))
    assert capsys.readouterr().err == "error: no rows for abc1234\n"
