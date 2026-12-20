"""Tests for the per-group report.

The file is ordered constants, functions, then tests.
"""

from crisol.application.perf.perf_csv import PerfRow
from crisol.application.perf.report import render_report
from crisol.domain.perf import PerfSummary


def row(
    probe: str,
    group: str,
    median: float,
    low: float | None = None,
    high: float | None = None,
    n: int = 7,
    status: str = "ok",
) -> PerfRow:
    """
    Build a row with a hand-chosen median and range.

    :param str probe: The probe name.
    :param str group: The probe group.
    :param float median: The median in seconds.
    :param float | None low: The minimum, the median when None.
    :param float | None high: The maximum, the median when None.
    :param int n: The number of runs.
    :param str status: The summary status.
    :returns: The row.
    :rtype: PerfRow
    """
    summary = PerfSummary(
        probe=probe,
        group=group,
        n=n,
        warmup=1,
        min_s=median if low is None else low,
        median_s=median,
        max_s=median if high is None else high,
        status=status,
    )
    return PerfRow(summary=summary)


def test_one_table_per_group_in_group_order() -> None:
    """
    :returns: None. A pass means each group has a heading, in the order
        cli, stack, memory, tooling, and empty groups have none.
    :rtype: None
    """
    rows = (
        row("tool.check", "tooling", 30.0),
        row("cli.help", "cli", 0.5),
        row("stack.load", "stack", 2.0),
    )
    text = render_report(rows)
    heads = [line for line in text.splitlines() if line.startswith("## ")]
    assert heads == ["## cli", "## stack", "## tooling"]


def test_rows_are_sorted_by_median_largest_first() -> None:
    """
    :returns: None. A pass means the probe with the larger median is
        listed first, and equal medians are ordered by name.
    :rtype: None
    """
    rows = (
        row("cli.b", "cli", 0.5),
        row("cli.a", "cli", 0.5),
        row("cli.doctor", "cli", 2.0),
    )
    text = render_report(rows)
    order = [text.index(name) for name in ("doctor", "cli.a", "cli.b")]
    assert order == sorted(order)


def test_row_shows_median_range_and_n() -> None:
    """
    :returns: None. A pass means the line holds the median, the minimum
        and maximum, and n.
    :rtype: None
    """
    text = render_report((row("cli.help", "cli", 0.5, 0.4, 0.75, n=7),))
    line = next(x for x in text.splitlines() if "cli.help" in x)
    assert "| 7 | 0.500 | 0.400 to 0.750 |" in line


def test_ratio_to_baseline_is_shown_with_two_decimals() -> None:
    """
    :returns: None. A pass means median over baseline median is printed,
        and a probe with no baseline prints a dash.
    :rtype: None
    """
    rows = (row("cli.help", "cli", 0.75), row("cli.new", "cli", 1.0))
    base = (row("cli.help", "cli", 0.5),)
    text = render_report(rows, base)
    help_line = next(x for x in text.splitlines() if "cli.help" in x)
    new_line = next(x for x in text.splitlines() if "cli.new" in x)
    assert "| 1.50x |" in help_line
    assert "| - |" in new_line


def test_no_baseline_gives_dash_ratio() -> None:
    """
    :returns: None. A pass means a report without a baseline prints a
        dash for every ratio.
    :rtype: None
    """
    text = render_report((row("cli.help", "cli", 0.5),))
    assert "| - |" in text


def test_zero_baseline_median_gives_dash() -> None:
    """
    :returns: None. A pass means no division by zero: a dash is printed.
    :rtype: None
    """
    text = render_report(
        (row("cli.help", "cli", 0.5),), (row("cli.help", "cli", 0.0),)
    )
    assert "| - |" in text
    assert "x |" not in text


def test_last_row_of_a_probe_wins() -> None:
    """
    :returns: None. A pass means a probe appended twice shows only the
        later run.
    :rtype: None
    """
    rows = (row("cli.help", "cli", 0.5), row("cli.help", "cli", 0.9))
    text = render_report(rows)
    assert text.count("cli.help") == 1
    assert "0.900" in text


def test_status_is_shown_when_not_ok() -> None:
    """
    :returns: None. A pass means a partial probe shows its status next
        to n, so it is not read as a full run.
    :rtype: None
    """
    text = render_report((row("cli.help", "cli", 0.5, n=2, status="partial"),))
    assert "partial" in text


def test_swap_first_and_second_call_are_apart() -> None:
    """
    :returns: None. A pass means the swap first and second call are in
        their own table, first before second, and not in the stack
        table.
    :rtype: None
    """
    rows = (
        row("stack.load", "stack", 2.0),
        row("stack.swap.second", "stack", 0.05),
        row("stack.swap.first", "stack", 2.5),
    )
    text = render_report(rows)
    heads = [line for line in text.splitlines() if line.startswith("## ")]
    assert heads == ["## stack", "## stack, swap first and second call"]
    swap_part = text.split("## stack, swap")[1]
    assert "stack.load" not in swap_part
    assert swap_part.index(".first") < swap_part.index(".second")


def test_report_never_uses_judging_words() -> None:
    """
    :returns: None. A pass means the text has no "slow" or "fast".
    :rtype: None
    """
    text = render_report(
        (row("cli.help", "cli", 5.0),), (row("cli.help", "cli", 0.1),)
    ).lower()
    assert "slow" not in text
    assert "fast" not in text


def test_empty_rows_give_a_plain_message() -> None:
    """
    :returns: None. A pass means no rows give one line, not an error.
    :rtype: None
    """
    assert render_report(()) == "No measurements.\n"
