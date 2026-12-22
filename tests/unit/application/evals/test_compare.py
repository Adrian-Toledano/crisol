"""Tests for the paired comparison of two eval runs.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from crisol.application.evals import compare
from crisol.application.evals.compare import (
    Rate,
    ReferenceBuildError,
    check_reference_build,
    compare_paired,
    pass_rate,
    summary_line,
)
from crisol.domain.evals import EvalResult

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def make_run(
    flags: Sequence[bool], model: str = "m", start: int = 0
) -> list[EvalResult]:
    """
    Build results with ids `item-<start>`, `item-<start+1>`, and so on.

    :param Sequence[bool] flags: Whether each item passed.
    :param str model: The model id.
    :param int start: The number of the first item.
    :returns: One result per flag.
    :rtype: list[EvalResult]
    """
    return [
        EvalResult(
            item_id=f"item-{start + index}",
            suite="gsm8k",
            passed=flag,
            detail="",
            model=model,
            at=NOW,
        )
        for index, flag in enumerate(flags)
    ]


def test_pass_rate_counts_passes() -> None:
    """
    Check the counts and the rate.

    :returns: None; a pass means 3 of 4 gives rate 0.75.
    :rtype: None
    """
    rate = pass_rate(make_run([True, True, True, False]))
    assert (rate.passes, rate.n, rate.rate) == (3, 4, 0.75)


def test_pass_rate_interval_contains_the_rate() -> None:
    """
    Check the interval brackets the rate inside 0 and 1.

    :returns: None; a pass means low <= rate <= high within [0, 1].
    :rtype: None
    """
    rate = pass_rate(make_run([True] * 7 + [False] * 3))
    assert 0.0 <= rate.low < rate.rate < rate.high <= 1.0


def test_pass_rate_interval_stays_inside_bounds_at_extremes() -> None:
    """
    Check all-pass and all-fail do not leave [0, 1].

    :returns: None; a pass means both intervals are inside [0, 1].
    :rtype: None
    """
    top = pass_rate(make_run([True] * 10))
    bottom = pass_rate(make_run([False] * 10))
    assert top.high <= 1.0
    assert top.low < 1.0
    assert bottom.low >= 0.0
    assert bottom.high > 0.0


def test_pass_rate_of_nothing_does_not_fail() -> None:
    """
    Check an empty list gives n=0 and the widest range.

    :returns: None; a pass means n is 0 and the range is [0, 1].
    :rtype: None
    """
    rate = pass_rate([])
    assert (rate.n, rate.rate, rate.low, rate.high) == (0, 0.0, 0.0, 1.0)


@pytest.mark.parametrize(
    ("n", "low_points", "high_points"),
    [(30, 16.0, 19.0), (50, 13.0, 15.0), (100, 9.0, 10.5), (541, 3.5, 4.5)],
)
def test_wilson_half_width_matches_the_plan_figures(
    n: int, low_points: float, high_points: float
) -> None:
    """
    Check the half-width at 50 percent is near the plan's figures.

    :param int n: The number of items.
    :param float low_points: The smallest accepted half-width in points.
    :param float high_points: The largest accepted half-width in points.
    :returns: None; a pass means the half-width is inside the range.
    :rtype: None
    """
    flags = [True] * (n // 2) + [False] * (n - n // 2)
    rate = pass_rate(make_run(flags))
    half = (rate.high - rate.low) / 2 * 100
    assert low_points <= half <= high_points


def test_paired_counts_the_four_cells() -> None:
    """
    Check each pair lands in the right cell.

    :returns: None; a pass means 1 of each cell is counted.
    :rtype: None
    """
    a = make_run([True, True, False, False])
    b = make_run([True, False, True, False])
    result = compare_paired(a, b)
    assert (result.both_pass, result.only_a) == (1, 1)
    assert (result.only_b, result.both_fail) == (1, 1)
    assert result.n == 4


def test_paired_matches_by_id_not_by_position() -> None:
    """
    Check the order of the results does not matter.

    :returns: None; a pass means reversed input gives the same counts.
    :rtype: None
    """
    a = make_run([True, False, True])
    b = list(reversed(make_run([True, False, True])))
    result = compare_paired(a, b)
    assert (result.both_pass, result.both_fail) == (2, 1)


def test_paired_difference_is_a_minus_b_over_n() -> None:
    """
    Check the difference sign and size.

    :returns: None; a pass means 3 only-A and 1 only-B of 4 gives 0.5.
    :rtype: None
    """
    a = make_run([True, True, True, False])
    b = make_run([False, False, False, False])
    b[3] = make_run([True], start=3)[0]
    result = compare_paired(a, b)
    assert (result.only_a, result.only_b) == (3, 1)
    assert result.difference == 0.5


def test_paired_all_equal_is_not_distinguishable() -> None:
    """
    Check identical runs give a zero difference and a zero interval.

    :returns: None; a pass means difference and range are 0, not
        distinguishable.
    :rtype: None
    """
    run = make_run([True, False, True])
    result = compare_paired(run, make_run([True, False, True]))
    assert (result.difference, result.low, result.high) == (0.0, 0.0, 0.0)
    assert result.distinguishable is False


def test_paired_all_discordant_one_way_is_distinguishable() -> None:
    """
    Check A winning every item excludes zero from the range.

    :returns: None; a pass means difference is 1 and the range is above 0.
    :rtype: None
    """
    result = compare_paired(make_run([True] * 20), make_run([False] * 20))
    assert result.difference == 1.0
    assert result.low > 0.0
    assert result.distinguishable is True


def test_paired_small_difference_is_noise() -> None:
    """
    Check a 1-item lead among many ties is not distinguishable.

    :returns: None; a pass means the range includes 0.
    :rtype: None
    """
    a = make_run([True] * 10 + [False] * 10)
    b = make_run([False] + [True] * 9 + [False] * 10)
    result = compare_paired(a, b)
    assert (result.only_a, result.only_b) == (1, 0)
    assert result.low < 0.0 < result.high
    assert result.distinguishable is False


def test_paired_few_discordant_pairs_are_not_distinguishable() -> None:
    """
    Check 4 wins for A and none for B is not enough (exact p is 0.125).

    :returns: None; a pass means not distinguishable, with p of 0.125.
    :rtype: None
    """
    a = make_run([True] * 4 + [False] * 96)
    b = make_run([False] * 100)
    result = compare_paired(a, b)
    assert (result.only_a, result.only_b) == (4, 0)
    assert result.p_value == pytest.approx(0.125)
    assert result.distinguishable is False


def test_paired_ten_discordant_pairs_one_way_are_distinguishable() -> None:
    """
    Check 10 wins for A and none for B is a real difference.

    :returns: None; a pass means distinguishable, with p below 0.05.
    :rtype: None
    """
    a = make_run([True] * 10 + [False] * 90)
    b = make_run([False] * 100)
    result = compare_paired(a, b)
    assert result.p_value == pytest.approx(2 / 1024)
    assert result.distinguishable is True


def test_paired_p_value_is_one_when_the_sides_split_evenly() -> None:
    """
    Check an even split of the discordant pairs gives p of 1, and that no
    discordant pair gives p of 1 too.

    :returns: None; a pass means p is capped at 1.
    :rtype: None
    """
    split = compare_paired(
        make_run([True] * 3 + [False] * 3), make_run([False] * 3 + [True] * 3)
    )
    assert split.p_value == 1.0
    assert compare_paired(make_run([True]), make_run([True])).p_value == 1.0


def test_paired_p_value_at_the_threshold_is_not_distinguishable() -> None:
    """
    Check 6 against 0 (p 0.03125) passes and 5 against 0 (p 0.0625) fails.

    :returns: None; a pass means the cut is strictly below 0.05.
    :rtype: None
    """
    six = compare_paired(make_run([True] * 6), make_run([False] * 6))
    five = compare_paired(make_run([True] * 5), make_run([False] * 5))
    assert six.distinguishable is True
    assert five.distinguishable is False


def test_paired_interval_follows_the_formula() -> None:
    """
    Check the half-width is 1.96 times the paired standard error.

    :returns: None; a pass means 8 only-A and 2 only-B of 20 matches.
    :rtype: None
    """
    a = make_run([True] * 8 + [False] * 2 + [True] * 10)
    b = make_run([False] * 8 + [True] * 2 + [True] * 10)
    result = compare_paired(a, b)
    half = 1.96 * ((10 - 36 / 20) ** 0.5) / 20
    assert result.difference == pytest.approx(0.3)
    assert result.low == pytest.approx(0.3 - half)
    assert result.high == pytest.approx(0.3 + half)


def test_paired_lists_items_missing_on_one_side() -> None:
    """
    Check unmatched ids are listed and left out of the pairs.

    :returns: None; a pass means the extra ids are named, n is the overlap.
    :rtype: None
    """
    a = make_run([True, True, True])
    b = make_run([True, True, True], start=1)
    result = compare_paired(a, b)
    assert result.n == 2
    assert result.missing_in_b == ("item-0",)
    assert result.missing_in_a == ("item-3",)


def test_paired_duplicate_id_raises_naming_it() -> None:
    """
    Check a repeated id on one side is refused.

    :returns: None; a pass means ValueError names the id.
    :rtype: None
    """
    a = make_run([True, False])
    a.append(make_run([True], start=1)[0])
    with pytest.raises(ValueError, match="item-1"):
        compare_paired(a, make_run([True, False]))


def test_paired_of_nothing_is_not_distinguishable() -> None:
    """
    Check two empty runs give n=0 and no verdict.

    :returns: None; a pass means n is 0 and distinguishable is False.
    :rtype: None
    """
    result = compare_paired([], [])
    assert result.n == 0
    assert result.distinguishable is False


def test_paired_with_no_overlap_has_n_zero() -> None:
    """
    Check runs with different ids compare nothing.

    :returns: None; a pass means n is 0 and both sides are listed.
    :rtype: None
    """
    result = compare_paired(make_run([True]), make_run([True], start=5))
    assert result.n == 0
    assert result.missing_in_a == ("item-5",)
    assert result.missing_in_b == ("item-0",)


def test_summary_line_for_noise() -> None:
    """
    Check the line shows the counts, the sign and the noise verdict.

    :returns: None; a pass means one line with the expected pieces.
    :rtype: None
    """
    a = make_run([True] * 10 + [False] * 10)
    b = make_run([False] + [True] * 9 + [False] * 10)
    line = summary_line(compare_paired(a, b))
    assert "\n" not in line
    assert line.startswith("A 10/20, B 9/20; difference +5.0 points")
    assert "(95% range -" in line
    assert "sign test p 1.000" in line
    assert line.endswith("not distinguishable from noise")


def test_summary_line_for_a_real_difference() -> None:
    """
    Check the line says the runs differ when the range excludes 0.

    :returns: None; a pass means a negative sign and the verdict.
    :rtype: None
    """
    result = compare_paired(make_run([False] * 20), make_run([True] * 20))
    line = summary_line(result)
    assert "difference -100.0 points" in line
    assert line.endswith("distinguishable")
    assert "not distinguishable" not in line


def test_summary_line_for_nothing_to_compare() -> None:
    """
    Check an empty comparison is still one honest line.

    :returns: None; a pass means a single line that says nothing matched.
    :rtype: None
    """
    line = summary_line(compare_paired([], []))
    assert "\n" not in line
    assert "no items in common" in line


def test_pass_rate_of_nothing_is_the_exact_empty_rate() -> None:
    """
    Check the empty rate field by field.

    :returns: None; a pass means 0 passes of 0 over the whole range.
    :rtype: None
    """
    assert pass_rate([]) == Rate(passes=0, n=0, rate=0.0, low=0.0, high=1.0)


def test_wilson_interval_matches_the_known_values() -> None:
    """
    Check the Wilson interval of 5 of 10 and its cut at 1.

    :returns: None; a pass means (0.2366, 0.7634) and a high end of 1.0
        for 5 of 5, where the formula gives a hair over 1.
    :rtype: None
    """
    rate = pass_rate(make_run([True] * 5 + [False] * 5))
    assert rate.low == pytest.approx(0.2366, abs=1e-4)
    assert rate.high == pytest.approx(0.7634, abs=1e-4)
    assert pass_rate(make_run([True] * 5)).high == 1.0


def test_a_duplicate_id_names_the_side() -> None:
    """
    Check the error says which run holds the repeated id.

    :returns: None; a pass means "in run A" for the first, "in run B" for
        the second.
    :rtype: None
    """
    twice = make_run([True]) + make_run([True])
    with pytest.raises(ValueError, match="in run A"):
        compare_paired(twice, make_run([True]))
    with pytest.raises(ValueError, match="in run B"):
        compare_paired(make_run([True]), twice)


def test_one_item_that_only_a_passes_has_a_point_range() -> None:
    """
    Check the smallest paired comparison: variance 0, so no spread.

    :returns: None; a pass means difference, low and high are all 1.0.
    :rtype: None
    """
    result = compare_paired(make_run([True]), make_run([False]))
    assert (result.difference, result.low, result.high) == (1.0, 1.0, 1.0)


def test_an_even_split_of_discordant_items_still_has_a_range() -> None:
    """
    Check 3 against 3 gives difference 0 but a range around it.

    :returns: None; a pass means low below 0 below high.
    :rtype: None
    """
    a = make_run([True] * 3 + [False] * 3 + [True] * 4)
    b = make_run([False] * 3 + [True] * 3 + [True] * 4)
    result = compare_paired(a, b)
    assert result.difference == 0.0
    assert result.low < 0.0 < result.high


def test_the_exact_test_never_disagrees_with_the_range() -> None:
    """
    Check that whenever the sign test says different, the range excludes 0.

    :returns: None; a pass means no split of up to 30 items breaks this.
    :rtype: None
    """
    for only_a in range(31):
        for only_b in range(31):
            a = make_run([True] * only_a + [False] * only_b)
            b = make_run([False] * only_a + [True] * only_b)
            result = compare_paired(a, b)
            if result.distinguishable:
                assert result.low > 0.0 or result.high < 0.0


def test_nothing_in_common_gives_the_exact_line() -> None:
    """
    Check the wording of the empty comparison.

    :returns: None; a pass means the whole line is as written.
    :rtype: None
    """
    line = summary_line(compare_paired([], []))
    assert line == "no items in common; nothing to compare"


def test_a_skewed_wilson_interval_of_one_in_three_is_pinned() -> None:
    """
    Check an interval that is not symmetric around the rate.

    :returns: None; a pass means 1 of 3 gives (0.0615, 0.7923).
    :rtype: None
    """
    rate = pass_rate(make_run([True, False, False]))
    assert rate.low == pytest.approx(0.06149, abs=1e-4)
    assert rate.high == pytest.approx(0.79235, abs=1e-4)


def test_a_p_value_equal_to_alpha_is_not_distinguishable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Pin the cut with a p-value of exactly 0.05, which no real count gives.

    :param pytest.MonkeyPatch monkeypatch: Replaces the sign test.
    :returns: None; a pass means 0.05 is not distinguishable.
    :rtype: None
    """
    monkeypatch.setattr(compare, "sign_test_p", lambda *_: 0.05)
    result = compare_paired(make_run([True]), make_run([False]))
    assert result.distinguishable is False


def test_the_range_is_zero_with_no_pairs_even_if_counts_are_given() -> None:
    """
    With n of 0 the range is all zeros, and it does not divide by n.

    :returns: None; a pass means (0.0, 0.0, 0.0) comes back.
    :rtype: None
    """
    assert compare._difference_range(1, 0, 0) == (0.0, 0.0, 0.0)


def test_an_unknown_server_build_message_is_exact() -> None:
    """
    Check the whole text when the server build is unknown.

    :returns: None; a pass means the message is as written.
    :rtype: None
    """
    expected = (
        "--against cannot tell this server's build (unknown build); "
        "the score is not compared across builds that are not known"
    )
    with pytest.raises(ReferenceBuildError) as error:
        check_reference_build(frozenset({"b1"}), "")
    assert str(error.value) == expected


def test_an_unknown_reference_build_message_is_exact() -> None:
    """
    Check the whole text when the reference rows have no build.

    :returns: None; a pass means the message is as written.
    :rtype: None
    """
    expected = (
        "the reference rows have an unknown build; run the reference "
        "again on this server (build b1)"
    )
    with pytest.raises(ReferenceBuildError) as error:
        check_reference_build(frozenset({""}), "b1")
    assert str(error.value) == expected
