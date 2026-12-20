"""Tests for the pure error, the t table and the curvature test.

The file is ordered constants, then tests.
"""

import math

import pytest

from crisol.application.tuning import error as error_module
from crisol.application.tuning.error import (
    PureError,
    curvature_test,
    pure_error,
    t_critical,
)
from crisol.domain.tuning_runs import RunKind, RunRecord, RunStatus
from tests.unit.application.tuning.analysis_support import (
    corners,
    make_record,
    make_records,
)

REPLICATED_VALUES = [10.0, 20.0, 14.0, 30.0, 12.0, 22.0, 14.0, 28.0]
CENTER = (0.0, 0.0)


def corner_records() -> list[RunRecord]:
    """
    Build two replicates of the 2x2 corners.

    :returns: Eight corner records.
    :rtype: list[RunRecord]
    """
    return make_records(corners(2) + corners(2), REPLICATED_VALUES)


def centers(first: float, second: float) -> list[RunRecord]:
    """
    Build two center records.

    :param float first: The first value.
    :param float second: The second value.
    :returns: Two center records with orders 9 and 10.
    :rtype: list[RunRecord]
    """
    return [
        make_record(9, CENTER, first, kind=RunKind.CENTER),
        make_record(10, CENTER, second, kind=RunKind.CENTER),
    ]


@pytest.mark.parametrize(
    ("df", "expected"),
    [(1, 12.706), (2, 4.303), (5, 2.571), (10, 2.228), (30, 2.042)],
)
def test_t_table_returns_the_two_sided_95_values(
    df: int, expected: float
) -> None:
    """
    The table holds the standard values for one to thirty degrees.

    :param int df: The degrees of freedom.
    :param float expected: The textbook value.
    :returns: None. A pass means the table value equals the textbook one.
    :rtype: None
    """
    assert t_critical(df) == pytest.approx(expected)


def test_t_table_beyond_thirty_steps_down_to_the_normal_value() -> None:
    """
    Large degrees of freedom use the next lower tabulated value.

    :returns: None. A pass means 45 gives the value for 40, and 10000
        gives 1.962.
    :rtype: None
    """
    assert t_critical(45) == pytest.approx(2.021)
    assert t_critical(10_000) == pytest.approx(1.962)


def test_t_table_refuses_zero_degrees() -> None:
    """
    There is no critical value without degrees of freedom.

    :returns: None. A pass means ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="degrees"):
        t_critical(0)


def test_pure_error_pools_the_replicate_pairs() -> None:
    """
    The pooled spread comes from groups of runs at the same point.

    :returns: None. A pass means SS 6 over 4 degrees, so sd is sqrt(1.5).
    :rtype: None
    """
    found = pure_error(corner_records(), "tps")
    assert found.df == 4
    assert found.sd == pytest.approx(math.sqrt(1.5))


def test_pure_error_adds_the_center_runs() -> None:
    """
    Center runs are one more group.

    :returns: None. A pass means SS 8 over 5 degrees.
    :rtype: None
    """
    found = pure_error(corner_records() + centers(17.0, 19.0), "tps")
    assert found.df == 5
    assert found.sd == pytest.approx(math.sqrt(1.6))


def test_pure_error_is_unknown_without_a_repeated_point() -> None:
    """
    One run per point gives no noise estimate.

    :returns: None. A pass means df 0 and no sd.
    :rtype: None
    """
    found = pure_error(make_records(corners(2), REPLICATED_VALUES[:4]), "tps")
    assert found == PureError(sd=None, df=0)


def test_pure_error_skips_failed_and_baseline_runs() -> None:
    """
    Only usable corner and center runs count.

    :returns: None. A pass means the extra runs change nothing.
    :rtype: None
    """
    extra = [
        make_record(11, (1.0, 1.0), 999.0, status=RunStatus.FAILED),
        make_record(12, (1.0, 1.0), 999.0, kind=RunKind.BASELINE),
    ]
    found = pure_error(corner_records() + extra, "tps")
    assert found.df == 4


def test_curvature_is_not_significant_for_a_small_difference() -> None:
    """
    A center near the corner mean shows no curvature.

    :returns: None. A pass means the means are 18 and 18.75 and the t
        ratio is -0.75 as worked by hand.
    :rtype: None
    """
    records = corner_records() + centers(17.0, 19.0)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert result.center_mean == pytest.approx(18.0)
    assert result.corner_mean == pytest.approx(18.75)
    assert result.difference == pytest.approx(-0.75)
    assert result.t_ratio == pytest.approx(-0.75)
    assert not result.significant
    assert not result.approximate


def test_curvature_is_significant_for_a_large_difference() -> None:
    """
    A center far from the corner mean is flagged against the table.

    :returns: None. A pass means t is 7.25, above 2.571 for 5 degrees,
        and the approximate flag is passed through.
    :rtype: None
    """
    records = corner_records() + centers(25.0, 27.0)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=True)
    assert result is not None
    assert result.t_ratio == pytest.approx(7.25)
    assert result.significant
    assert result.approximate


def test_curvature_needs_center_runs() -> None:
    """
    Without centers there is nothing to test.

    :returns: None. A pass means None.
    :rtype: None
    """
    records = corner_records()
    noise = pure_error(records, "tps")
    assert curvature_test(records, "tps", noise, approximate=False) is None


def test_curvature_without_noise_has_no_t_ratio() -> None:
    """
    Without a noise estimate the test cannot judge.

    :returns: None. A pass means t is None and significant is False.
    :rtype: None
    """
    records = make_records(corners(2), REPLICATED_VALUES[:4])
    records.append(make_record(9, CENTER, 40.0, kind=RunKind.CENTER))
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert result.t_ratio is None
    assert not result.significant


def test_curvature_with_exactly_zero_noise_flags_any_difference() -> None:
    """
    A deterministic response that bends is flagged without a t ratio.

    :returns: None. A pass means t is None and significant is True.
    :rtype: None
    """
    records = make_records(corners(2) * 2, [10.0, 20.0, 14.0, 30.0] * 2)
    records += centers(5.0, 5.0)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert result.t_ratio is None
    assert result.significant


@pytest.mark.parametrize(
    ("df", "expected"),
    [
        (31, 2.042),
        (39, 2.042),
        (40, 2.021),
        (59, 2.021),
        (60, 2.000),
        (119, 2.000),
        (120, 1.980),
        (999, 1.980),
        (1000, 1.962),
        (5000, 1.962),
    ],
)
def test_t_table_steps_between_the_large_rows(
    df: int, expected: float
) -> None:
    """
    Above thirty degrees the next lower row is used.

    :param int df: The degrees of freedom.
    :param float expected: The table value.
    :returns: None. A pass means each boundary gives its own row.
    :rtype: None
    """
    assert t_critical(df) == expected


def test_t_table_refuses_zero_degrees_with_a_message() -> None:
    """
    Zero degrees is refused and one is the largest value.

    :returns: None. A pass means ValueError at 0 and 12.706 at 1.
    :rtype: None
    """
    with pytest.raises(ValueError, match="at least 1"):
        t_critical(0)
    assert t_critical(1) == 12.706


def test_curvature_is_significant_when_the_ratio_equals_the_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A ratio exactly at the table value counts as significant.

    :param pytest.MonkeyPatch monkeypatch: Pins the table value.
    :returns: None. A pass means significant at equality and not above it.
    :rtype: None
    """
    records = corner_records() + centers(17.0, 19.0)
    noise = pure_error(records, "tps")
    ratio = curvature_test(records, "tps", noise, False)
    assert ratio is not None
    assert ratio.t_ratio is not None
    edge = abs(ratio.t_ratio)
    monkeypatch.setattr(error_module, "t_critical", lambda _df: edge)
    at_edge = curvature_test(records, "tps", noise, False)
    monkeypatch.setattr(error_module, "t_critical", lambda _df: edge + 0.01)
    above = curvature_test(records, "tps", noise, False)
    assert at_edge is not None
    assert above is not None
    assert at_edge.significant
    assert not above.significant


def test_curvature_below_the_corners_is_significant() -> None:
    """
    A large negative difference is flagged like a positive one.

    :returns: None. A pass means t is negative and significant.
    :rtype: None
    """
    records = corner_records() + centers(11.0, 13.0)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert result.t_ratio is not None
    assert result.t_ratio < 0
    assert result.significant


def test_curvature_ratio_divides_by_the_error_of_the_difference() -> None:
    """
    The ratio is the difference over sd times sqrt(1/centers + 1/corners).

    :returns: None. A pass means the ratio matches the formula for a
        noise whose standard deviation is not 1.
    :rtype: None
    """
    values = [10.0, 20.0, 14.0, 30.0, 14.0, 24.0, 18.0, 34.0]
    records = make_records(corners(2) + corners(2), values)
    records += centers(40.0, 44.0)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert noise.sd is not None
    assert noise.sd != pytest.approx(1.0)
    error = noise.sd * math.sqrt(1 / 2 + 1 / 8)
    assert result.t_ratio == pytest.approx(result.difference / error)
    assert result.response == "tps"


def test_zero_noise_and_zero_difference_is_not_significant() -> None:
    """
    A deterministic response whose centers sit on the corner mean is flat.

    :returns: None. A pass means t is None and significant is False.
    :rtype: None
    """
    records = make_records(corners(2) * 2, [10.0, 20.0, 14.0, 30.0] * 2)
    records += centers(18.5, 18.5)
    noise = pure_error(records, "tps")
    result = curvature_test(records, "tps", noise, approximate=False)
    assert result is not None
    assert result.difference == pytest.approx(0.0)
    assert result.t_ratio is None
    assert not result.significant


def test_zero_degrees_message_reads_in_full() -> None:
    """
    The refusal says what is expected.

    :returns: None; a pass means the whole message.
    :rtype: None
    """
    with pytest.raises(
        ValueError, match=r"^degrees of freedom must be at least 1$"
    ):
        t_critical(0)
