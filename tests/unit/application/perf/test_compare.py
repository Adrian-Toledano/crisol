"""Tests for the comparison of two commits.

The file is ordered constants, functions, then tests.
"""

from crisol.application.perf.compare import (
    ABOVE,
    BELOW,
    NOT_COMPARABLE,
    ONLY_A,
    ONLY_B,
    OVERLAP,
    compare_commits,
    ranges_overlap,
    ratio_text,
    render_comparison,
    rows_of,
)
from crisol.application.perf.perf_csv import PerfRow
from crisol.domain.perf import PerfSummary

SHA_A = "aaaa1111"
SHA_B = "bbbb2222"


def row(
    sha: str,
    probe: str,
    low: float,
    median: float,
    high: float,
    group: str = "cli",
    n: int = 7,
    status: str = "ok",
) -> PerfRow:
    """
    Build a row of a commit with a hand-chosen range.

    :param str sha: The commit.
    :param str probe: The probe name.
    :param float low: The minimum in seconds.
    :param float median: The median in seconds.
    :param float high: The maximum in seconds.
    :param str group: The probe group.
    :param int n: How many runs the row stands for.
    :param str status: The status of the row.
    :returns: The row.
    :rtype: PerfRow
    """
    summary = PerfSummary(
        probe=probe,
        group=group,
        n=n,
        warmup=1,
        min_s=low,
        median_s=median,
        max_s=high,
        status=status,
    )
    return PerfRow(summary=summary, git_sha=sha)


def verdict_of(*rows: PerfRow) -> str:
    """
    Compare the commits and return the verdict of the first probe.

    :param PerfRow rows: The rows of both commits.
    :returns: The verdict.
    :rtype: str
    """
    return compare_commits(rows, SHA_A, SHA_B)[0].verdict


def test_disjoint_ranges_above_are_marked_above() -> None:
    """
    :returns: None. A pass means B's range wholly over A's is a change.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
        row(SHA_B, "cli.help", 0.7, 0.8, 0.9),
    )
    assert got == ABOVE


def test_disjoint_ranges_below_are_marked_below() -> None:
    """
    :returns: None. A pass means B's range wholly under A's is a change.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.help", 0.7, 0.8, 0.9),
        row(SHA_B, "cli.help", 0.4, 0.5, 0.6),
    )
    assert got == BELOW


def test_overlapping_ranges_are_not_a_change() -> None:
    """
    :returns: None. A pass means a bigger median with overlapping ranges
        is not marked.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.help", 0.4, 0.5, 0.7),
        row(SHA_B, "cli.help", 0.6, 0.8, 0.9),
    )
    assert got == OVERLAP


def test_touching_ranges_count_as_overlap() -> None:
    """
    :returns: None. A pass means ranges sharing one value overlap.
    :rtype: None
    """
    assert ranges_overlap(0.4, 0.6, 0.6, 0.9)
    assert ranges_overlap(0.6, 0.9, 0.4, 0.6)
    assert not ranges_overlap(0.4, 0.59, 0.6, 0.9)


def test_a_single_run_is_not_comparable() -> None:
    """
    :returns: None. A pass means disjoint figures of one run each are not
        called a change: one run has no range to overlap or not.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.imports", 0.4, 0.4, 0.4, n=1),
        row(SHA_B, "cli.imports", 0.9, 0.9, 0.9, n=1),
    )
    assert got == NOT_COMPARABLE


def test_a_zero_width_range_is_not_comparable_on_either_side() -> None:
    """
    :returns: None. A pass means a side whose min equals its max (a
        median stored as three equal runs) is not comparable, whichever
        side it is.
    :rtype: None
    """
    narrow = row(SHA_A, "stack.first_token", 0.4, 0.4, 0.4)
    wide = row(SHA_B, "stack.first_token", 0.7, 0.8, 0.9)
    assert verdict_of(narrow, wide) == NOT_COMPARABLE
    other = row(SHA_A, "stack.first_token", 0.7, 0.8, 0.9)
    flat = row(SHA_B, "stack.first_token", 0.4, 0.4, 0.4)
    assert verdict_of(other, flat) == NOT_COMPARABLE


def test_a_row_that_is_not_ok_is_not_comparable() -> None:
    """
    :returns: None. A pass means a refused or failed side (zero times) is
        not compared, so it cannot show as a change.
    :rtype: None
    """
    for status in ("refused", "failed", "partial"):
        got = verdict_of(
            row(SHA_A, "stack.load", 1.0, 2.0, 3.0),
            row(SHA_B, "stack.load", 0.0, 0.0, 0.0, status=status),
        )
        assert got == NOT_COMPARABLE


def test_the_text_says_a_probe_is_not_comparable() -> None:
    """
    :returns: None. A pass means the table line carries the verdict text.
    :rtype: None
    """
    rows = (
        row(SHA_A, "cli.imports", 0.4, 0.4, 0.4, n=1),
        row(SHA_B, "cli.imports", 0.9, 0.9, 0.9, n=1),
    )
    text = render_comparison(SHA_A, SHA_B, compare_commits(rows, SHA_A, SHA_B))
    assert "not comparable" in text


def test_probe_in_one_commit_only_is_named() -> None:
    """
    :returns: None. A pass means a probe measured in only one commit is
        marked only A or only B, never a change.
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "cli.old", 1, 1, 1),
            row(SHA_B, "cli.new", 1, 1, 1),
        ),
        SHA_A,
        SHA_B,
    )
    by_probe = {c.probe: c.verdict for c in result}
    assert by_probe == {"cli.old": ONLY_A, "cli.new": ONLY_B}


def test_other_commits_are_ignored() -> None:
    """
    :returns: None. A pass means rows of a third commit do not count.
    :rtype: None
    """
    result = compare_commits(
        (
            row("cccc3333", "cli.help", 9, 9, 9),
            row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
            row(SHA_B, "cli.help", 0.4, 0.5, 0.6),
        ),
        SHA_A,
        SHA_B,
    )
    assert [c.verdict for c in result] == [OVERLAP]


def test_a_short_sha_matches_the_start_of_a_full_one() -> None:
    """
    :returns: None. A pass means "aaaa" finds rows tagged "aaaa1111".
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
            row(SHA_B, "cli.help", 0.7, 0.8, 0.9),
        ),
        "aaaa",
        "bbbb",
    )
    assert [c.verdict for c in result] == [ABOVE]


def test_last_row_of_a_probe_in_a_commit_wins() -> None:
    """
    :returns: None. A pass means a repeated probe uses its later row.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
        row(SHA_A, "cli.help", 0.1, 0.2, 0.3),
        row(SHA_B, "cli.help", 0.4, 0.5, 0.6),
    )
    assert got == ABOVE


def test_comparisons_follow_group_order_then_name() -> None:
    """
    :returns: None. A pass means stack comes after cli, names sorted.
    :rtype: None
    """
    rows = (
        row(SHA_A, "stack.load", 1, 1, 1, group="stack"),
        row(SHA_A, "cli.b", 1, 1, 1),
        row(SHA_A, "cli.a", 1, 1, 1),
    )
    names = [c.probe for c in compare_commits(rows, SHA_A, SHA_B)]
    assert names == ["cli.a", "cli.b", "stack.load"]


def test_rendering_shows_median_range_ratio_and_verdict() -> None:
    """
    :returns: None. A pass means one line holds both medians, both
        ranges, the ratio and the marker.
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
            row(SHA_B, "cli.help", 0.7, 0.75, 0.9),
        ),
        SHA_A,
        SHA_B,
    )
    text = render_comparison(SHA_A, SHA_B, result)
    line = next(x for x in text.splitlines() if "cli.help" in x)
    assert "0.500 (0.400 to 0.600)" in line
    assert "0.750 (0.700 to 0.900)" in line
    assert "1.50x" in line
    assert ABOVE in line
    assert SHA_A in text
    assert SHA_B in text


def test_rendering_a_missing_side_uses_dashes() -> None:
    """
    :returns: None. A pass means an absent side prints "-" and no ratio.
    :rtype: None
    """
    result = compare_commits((row(SHA_A, "cli.old", 1, 1, 1),), SHA_A, SHA_B)
    line = next(
        x
        for x in render_comparison(SHA_A, SHA_B, result).splitlines()
        if "cli.old" in x
    )
    assert "| - | - |" in line


def test_rendering_never_uses_judging_words() -> None:
    """
    :returns: None. A pass means no "slow" or "fast" in the text.
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
            row(SHA_B, "cli.help", 0.7, 0.8, 0.9),
        ),
        SHA_A,
        SHA_B,
    )
    text = render_comparison(SHA_A, SHA_B, result).lower()
    assert "slow" not in text
    assert "fast" not in text


def test_rendering_nothing_gives_a_plain_message() -> None:
    """
    :returns: None. A pass means no matching rows give one line.
    :rtype: None
    """
    text = render_comparison(SHA_A, SHA_B, ())
    assert "No measurements" in text


def test_rendering_names_the_unit_of_the_speed_probe() -> None:
    """
    :returns: None. A pass means the speed probe line says its figures
        are seconds per token, since a ratio above 1 then means fewer
        tokens per second.
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "stack.tokens_per_s", 0.02, 0.025, 0.03, "stack"),
            row(SHA_B, "stack.tokens_per_s", 0.04, 0.05, 0.06, "stack"),
        ),
        SHA_A,
        SHA_B,
    )
    text = render_comparison(SHA_A, SHA_B, result)
    assert "stack.tokens_per_s (s per token)" in text


def test_touching_ranges_are_an_overlap_verdict() -> None:
    """
    :returns: None. A pass means A 0.4 to 0.6 and B 0.6 to 0.8, sharing
        the value 0.6, give the overlap verdict and not a change.
    :rtype: None
    """
    got = verdict_of(
        row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
        row(SHA_B, "cli.help", 0.6, 0.7, 0.8),
    )
    assert got == OVERLAP


def test_the_ratio_is_a_dash_when_the_median_of_a_is_zero() -> None:
    """
    :returns: None. A pass means no division by zero: a dash for a zero
        median in A, and the ratio for a normal one.
    :rtype: None
    """
    zero = row(SHA_A, "cli.help", 0.0, 0.0, 0.0).summary
    two = row(SHA_B, "cli.help", 1.0, 2.0, 3.0).summary
    one = row(SHA_A, "cli.help", 1.0, 1.0, 1.0).summary
    assert ratio_text(zero, two) == "-"
    assert ratio_text(one, two) == "2.00x"


def test_rows_follow_group_index_then_probe_name() -> None:
    """
    :returns: None. A pass means the groups come in `PROBE_GROUPS` order
        (stack before memory) even where the names say the opposite, and
        the names of one group are sorted.
    :rtype: None
    """
    rows = (
        row(SHA_A, "memory.a", 1, 1, 1, group="memory"),
        row(SHA_A, "stack.z", 1, 1, 1, group="stack"),
        row(SHA_A, "stack.m", 1, 1, 1, group="stack"),
        row(SHA_A, "cli.y", 1, 1, 1),
    )
    names = [c.probe for c in compare_commits(rows, SHA_A, SHA_B)]
    assert names == ["cli.y", "stack.m", "stack.z", "memory.a"]


def test_an_empty_sha_selects_no_rows() -> None:
    """
    :returns: None. A pass means "" does not match every commit, as a
        bare prefix test would.
    :rtype: None
    """
    rows = [row(SHA_A, "cli.help", 1, 1, 1)]
    assert rows_of(rows, "") == []
    assert compare_commits(rows, "", "") == ()


def test_two_runs_with_a_range_are_comparable() -> None:
    """
    :returns: None. A pass means n of 2 is enough, and n of 1 is not even
        when the range is not empty.
    :rtype: None
    """
    two = (
        row(SHA_A, "cli.help", 0.4, 0.5, 0.6, n=2),
        row(SHA_B, "cli.help", 1.8, 2.0, 2.2, n=2),
    )
    one = (
        row(SHA_A, "cli.help", 0.4, 0.5, 0.6, n=1),
        row(SHA_B, "cli.help", 1.8, 2.0, 2.2, n=1),
    )
    assert verdict_of(*two) == ABOVE
    assert verdict_of(*one) == NOT_COMPARABLE


def test_the_rendered_table_has_one_line_per_probe() -> None:
    """
    :returns: None. A pass means the heading, the header and each probe
        sit on lines of their own, and the text ends with one newline.
    :rtype: None
    """
    result = compare_commits(
        (
            row(SHA_A, "cli.help", 0.4, 0.5, 0.6),
            row(SHA_A, "cli.doctor", 0.4, 0.5, 0.6),
        ),
        SHA_A,
        SHA_B,
    )
    lines = render_comparison(SHA_A, SHA_B, result).split("\n")
    assert lines[0] == f"## A = {SHA_A}, B = {SHA_B}"
    assert lines[-1] == ""
    assert lines[-2].startswith("| cli | cli.help ")
    assert lines[-3].startswith("| cli | cli.doctor ")
    assert lines[-4].startswith("|---")
