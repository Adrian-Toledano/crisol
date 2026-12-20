"""Tests for the repeatability statistics and the smallest visible effect.

The file is ordered constants, then tests.
"""

import math

import pytest

from crisol.application.tuning.repeatability import repeatability
from crisol.domain.tuning_runs import RunKind, RunRecord, RunStatus
from tests.unit.application.tuning.analysis_support import make_record

BASELINE_VALUES = [100.0, 102.0, 98.0, 100.0]
DESIGN_RUNS = 16


def baselines(values: list[float]) -> list[RunRecord]:
    """
    Build usable baseline records.

    :param list[float] values: One value per record.
    :returns: The records, ordered from 1.
    :rtype: list[RunRecord]
    """
    return [
        make_record(i + 1, (0.0, 0.0), v, kind=RunKind.BASELINE)
        for i, v in enumerate(values)
    ]


def test_statistics_match_the_hand_computation() -> None:
    """
    Four baseline runs give the mean, sd and cv worked by hand.

    :returns: None. A pass means mean 100, sd sqrt(8/3) and cv 1.633 %.
    :rtype: None
    """
    result = repeatability(baselines(BASELINE_VALUES), "tps", DESIGN_RUNS)
    sd = math.sqrt(8 / 3)
    assert result.response == "tps"
    assert result.runs == 4
    assert result.mean == pytest.approx(100.0)
    assert result.sd == pytest.approx(sd)
    assert result.cv_pct == pytest.approx(sd)


def test_smallest_visible_effect_uses_the_table_and_the_design_size() -> None:
    """
    The smallest effect is t(3 df) times twice the sd over sqrt(runs).

    :returns: None. A pass means 3.182 * 2 * sd / 4.
    :rtype: None
    """
    result = repeatability(baselines(BASELINE_VALUES), "tps", DESIGN_RUNS)
    expected = 3.182 * 2 * math.sqrt(8 / 3) / 4
    assert result.smallest_visible_effect == pytest.approx(expected)


def test_a_bigger_design_sees_smaller_effects() -> None:
    """
    More runs lower the bar.

    :returns: None. A pass means 64 runs give half the bar of 16.
    :rtype: None
    """
    small = repeatability(baselines(BASELINE_VALUES), "tps", 16)
    large = repeatability(baselines(BASELINE_VALUES), "tps", 64)
    ratio = small.smallest_visible_effect / large.smallest_visible_effect
    assert ratio == pytest.approx(2.0)


def test_only_usable_baseline_runs_count() -> None:
    """
    Failed runs, other kinds and runs without the value are skipped.

    :returns: None. A pass means 4 runs are counted, not 7.
    :rtype: None
    """
    extra = [
        make_record(
            10,
            (0.0, 0.0),
            1.0,
            kind=RunKind.BASELINE,
            status=RunStatus.FAILED,
        ),
        make_record(11, (0.0, 0.0), 1.0, kind=RunKind.CENTER),
        make_record(12, (0.0, 0.0), None, kind=RunKind.BASELINE),
    ]
    result = repeatability(
        baselines(BASELINE_VALUES) + extra, "tps", DESIGN_RUNS
    )
    assert result.runs == 4


def test_identical_runs_have_zero_spread() -> None:
    """
    A deterministic response has sd 0 and a bar of 0.

    :returns: None. A pass means sd, cv and the bar are all 0.
    :rtype: None
    """
    result = repeatability(baselines([5.0, 5.0, 5.0]), "tps", DESIGN_RUNS)
    assert result.sd == 0.0
    assert result.cv_pct == 0.0
    assert result.smallest_visible_effect == 0.0


def test_a_zero_mean_gives_a_zero_cv() -> None:
    """
    The percentage is left at 0 rather than dividing by zero.

    :returns: None. A pass means cv_pct is 0 for runs that average 0.
    :rtype: None
    """
    result = repeatability(baselines([-1.0, 1.0]), "tps", DESIGN_RUNS)
    assert result.cv_pct == 0.0


def test_fewer_than_two_runs_are_refused() -> None:
    """
    A spread needs two runs.

    :returns: None. A pass means ValueError naming the response.
    :rtype: None
    """
    with pytest.raises(ValueError, match="tps"):
        repeatability(baselines([1.0]), "tps", DESIGN_RUNS)


def test_a_design_without_runs_is_refused() -> None:
    """
    The design size must be positive.

    :returns: None. A pass means ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="design_runs"):
        repeatability(baselines(BASELINE_VALUES), "tps", 0)


def test_a_negative_mean_gives_a_positive_cv() -> None:
    """
    The percentage uses the size of the mean.

    :returns: None. A pass means cv is sd over |mean| times 100.
    :rtype: None
    """
    result = repeatability(baselines([-98.0, -102.0]), "tps", DESIGN_RUNS)
    assert result.cv_pct == pytest.approx(result.sd / 100.0 * 100.0)
    assert result.cv_pct > 0


def test_one_design_run_is_allowed_and_zero_is_not() -> None:
    """
    The design size floor is 1, with the whole message.

    :returns: None; a pass means 1 works and 0 raises the exact text.
    :rtype: None
    """
    assert repeatability(baselines([1.0, 3.0]), "tps", 1).runs == 2
    with pytest.raises(ValueError, match=r"^design_runs must be at least 1$"):
        repeatability(baselines([1.0, 3.0]), "tps", 0)
