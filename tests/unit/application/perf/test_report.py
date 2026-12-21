"""Tests for the per-group report.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from datetime import datetime

import pytest

from crisol.application.perf.perf_csv import PerfRow
from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.report import (
    latest_rows,
    probe_label,
    render_baseline_doc,
    render_report,
)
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


def test_a_later_refused_row_does_not_replace_a_good_one() -> None:
    """
    :returns: None. A pass means the table shows the last ok row of a
        probe when a later row was refused or failed.
    :rtype: None
    """
    good = row("stack.load", "stack", 2.0)
    bad = row("stack.load", "stack", 0.0, status="refused")
    latest = latest_rows([good, bad])
    assert latest[("stack", "stack.load")] is good


def test_a_refusal_is_shown_when_the_probe_never_ran_ok() -> None:
    """
    :returns: None. A pass means with no ok row the last row (the
        refusal) is the one shown.
    :rtype: None
    """
    first = row("stack.load", "stack", 0.0, status="failed")
    last = row("stack.load", "stack", 0.0, status="refused")
    latest = latest_rows([first, last])
    assert latest[("stack", "stack.load")] is last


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


def stamped(
    item: PerfRow,
    sha: str = "abc1234",
    machine: str = "i7-8700, RTX 4060",
    build: str = "llama-swap 200",
    when: datetime | None = datetime(2026, 12, 20, 14, 3),
) -> PerfRow:
    """
    Add the commit, machine, build and time to a row.

    :param PerfRow item: The row.
    :param str sha: The commit.
    :param str machine: The machine text.
    :param str build: The llama-swap build.
    :param datetime | None when: The time of the run.
    :returns: The row with those fields.
    :rtype: PerfRow
    """
    return replace(
        item,
        git_sha=sha,
        machine=machine,
        llama_swap_build=build,
        timestamp=when,
    )


def test_baseline_doc_records_machine_build_commit_and_date() -> None:
    """
    :returns: None. A pass means the document names the machine, the
        build, the commit and the date of the latest run.
    :rtype: None
    """
    rows = (
        stamped(row("cli.help", "cli", 0.5)),
        stamped(row("cli.doctor", "cli", 1.0), when=datetime(2026, 12, 21)),
    )
    text = render_baseline_doc(rows, "abc1234")
    assert "i7-8700, RTX 4060" in text
    assert "llama-swap 200" in text
    assert "abc1234" in text
    assert "2026-12-21" in text


def test_baseline_doc_records_the_range_of_n() -> None:
    """
    :returns: None. A pass means the smallest and largest n are listed.
    :rtype: None
    """
    rows = (
        stamped(row("cli.help", "cli", 0.5, n=3)),
        stamped(row("cli.doctor", "cli", 1.0, n=7)),
    )
    assert "N: 3 to 7" in render_baseline_doc(rows, "abc1234")


def test_baseline_doc_has_the_group_tables() -> None:
    """
    :returns: None. A pass means the report tables are in the document.
    :rtype: None
    """
    rows = (stamped(row("cli.help", "cli", 0.5)),)
    assert "## cli" in render_baseline_doc(rows, "abc1234")


def test_baseline_doc_ignores_other_commits() -> None:
    """
    :returns: None. A pass means rows of another commit are left out.
    :rtype: None
    """
    rows = (
        stamped(row("cli.help", "cli", 0.5)),
        stamped(row("cli.other", "cli", 9.0), sha="zzzz"),
    )
    assert "cli.other" not in render_baseline_doc(rows, "abc1234")


def test_baseline_doc_without_a_date_says_unknown() -> None:
    """
    :returns: None. A pass means no timestamps print "unknown", not an
        error.
    :rtype: None
    """
    rows = (stamped(row("cli.help", "cli", 0.5), when=None),)
    assert "Date: unknown" in render_baseline_doc(rows, "abc1234")


def test_baseline_doc_for_a_commit_without_rows_says_so() -> None:
    """
    :returns: None. A pass means no rows give the plain message.
    :rtype: None
    """
    text = render_baseline_doc((), "abc1234")
    assert "No measurements" in text


def test_the_speed_probe_shows_tokens_per_second() -> None:
    """
    :returns: None. A pass means a speed row stored as 0.025 s per token
        is labelled with its seconds per token and 40.0 tokens/s, and
        another probe keeps its plain name.
    :rtype: None
    """
    text = render_report((row("stack.tokens_per_s", "stack", 0.025),))
    assert "s per token, 40.0 tokens/s" in text
    assert probe_label("cli.help", 0.5) == "cli.help"


def test_a_speed_label_without_a_median_names_only_the_unit() -> None:
    """
    :returns: None. A pass means no median gives the unit alone.
    :rtype: None
    """
    label = probe_label("stack.tokens_per_s")
    assert label == "stack.tokens_per_s (s per token)"


def headings(text: str) -> list[str]:
    """
    List the table headings of a report.

    :param str text: The report.
    :returns: The `## ` lines.
    :rtype: list[str]
    """
    return [line for line in text.splitlines() if line.startswith("## ")]


def test_a_name_needs_the_swap_mark_and_the_suffix_to_be_a_swap_call() -> None:
    """
    :returns: None. A pass means `cli.first` (a suffix without the mark)
        and `stack.swap.other` (the mark without a suffix) stay in the
        table of their group, and no swap table is made.
    :rtype: None
    """
    rows = (
        row("cli.first", "cli", 0.5),
        row("stack.swap.other", "stack", 1.0),
    )
    assert headings(render_report(rows)) == ["## cli", "## stack"]


def test_a_swap_only_group_prints_no_empty_plain_table() -> None:
    """
    :returns: None. A pass means a stack group with only the two swap
        calls has the swap table and no `## stack` heading.
    :rtype: None
    """
    rows = (
        row("stack.swap.second", "stack", 0.5),
        row("stack.swap.first", "stack", 1.0),
    )
    text = render_report(rows)
    assert headings(text) == ["## stack, swap first and second call"]
    assert text.index("swap.first") < text.index("swap.second")


def test_the_speed_label_with_a_zero_median_does_not_divide() -> None:
    """
    :returns: None. A pass means a zero median gives the unit alone.
    :rtype: None
    """
    label = probe_label("stack.tokens_per_s", 0.0)
    assert label == "stack.tokens_per_s (s per token)"


def test_the_baseline_doc_of_an_empty_sha_says_there_are_no_rows() -> None:
    """
    :returns: None. A pass means "" matches no commit, not every one.
    :rtype: None
    """
    rows = (stamped(row("cli.help", "cli", 0.5)),)
    assert "No measurements" in render_baseline_doc(rows, "")


def test_the_baseline_doc_lists_values_in_first_seen_order() -> None:
    """
    :returns: None. A pass means two machines are written in the order
        they first appear, not sorted, with a repeat once.
    :rtype: None
    """
    rows = (
        stamped(row("cli.a", "cli", 0.5), machine="zeta"),
        stamped(row("cli.b", "cli", 0.4), machine="alpha"),
        stamped(row("cli.c", "cli", 0.3), machine="zeta"),
    )
    assert "- Machine: zeta; alpha\n" in render_baseline_doc(rows, "abc")


def test_the_baseline_doc_is_written_whole() -> None:
    """
    :returns: None. A pass means the document is exactly the title, the
        six facts with their names (an unknown one says so), and the
        table with its rows on separate lines.
    :rtype: None
    """
    rows = (
        stamped(row("cli.help", "cli", 0.5, n=3)),
        stamped(row("cli.doctor", "cli", 1.0, n=7)),
    )
    assert render_baseline_doc(rows, "abc1234") == (
        "# Performance baseline\n\n"
        "- Commit: abc1234\n"
        "- Machine: i7-8700, RTX 4060\n"
        "- llama-swap build: llama-swap 200\n"
        "- Version: unknown\n"
        "- Date: 2026-12-20\n"
        "- N: 3 to 7\n\n"
        "## cli\n\n"
        "| probe | n | median (s) | range (s) | ratio to baseline"
        " | status |\n"
        "|---|---|---|---|---|---|\n"
        "| cli.doctor | 7 | 1.000 | 1.000 to 1.000 | - | ok |\n"
        "| cli.help | 3 | 0.500 | 0.500 to 0.500 | - | ok |\n"
    )


def test_the_baseline_doc_of_a_prefix_of_two_commits_is_refused() -> None:
    """
    :returns: None. A pass means the doc stops with an error that names
        both commits instead of mixing their rows.
    :rtype: None
    """
    rows = (
        stamped(row("cli.help", "cli", 0.5), sha="abc1111"),
        stamped(row("cli.other", "cli", 9.0), sha="abc2222"),
    )
    with pytest.raises(PerfError, match="abc2222"):
        render_baseline_doc(rows, "abc")
