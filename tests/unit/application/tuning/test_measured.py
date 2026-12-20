"""Tests for the best measured setting and the Pareto listing.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from crisol.application.tuning.measured import (
    best_measured,
    measured_points,
    pareto_front,
    response_mean,
)
from crisol.domain.tuning import Comparator, Goal, Limit, Objective, RunSetting
from crisol.domain.tuning_runs import (
    MeasuredPoint,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

START = StartState(40.0, False, 0, False)
LIMITS = (Limit("vram", Comparator.LE, 6500),)
OBJECTIVE = Objective("tps", Goal.MAXIMIZE, LIMITS)


def record(
    coded: tuple[float, ...],
    tps: float,
    vram: float,
    kind: RunKind = RunKind.CORNER,
    status: RunStatus = RunStatus.OK,
) -> RunRecord:
    """
    Build a run record with two responses.

    :param tuple[float, ...] coded: The coded point.
    :param float tps: The speed.
    :param float vram: The memory.
    :param RunKind kind: The run kind.
    :param RunStatus status: How the run ended.
    :returns: The record.
    :rtype: RunRecord
    """
    planned = PlannedRun(1, 1, 1, kind, 1, coded)
    error = "boom" if status is RunStatus.FAILED else ""
    return RunRecord(
        planned,
        status,
        RunSetting(()),
        (("tps", tps), ("vram", vram)),
        START,
        "b1",
        datetime(2026, 1, 1, tzinfo=UTC),
        1.0,
        error,
    )


def point(
    tps: float, vram: float, coded: tuple[float, ...] = (1.0,)
) -> MeasuredPoint:
    """
    Build a measured point.

    :param float tps: The mean speed.
    :param float vram: The mean memory.
    :param tuple[float, ...] coded: The coded point.
    :returns: The point, flagged by the memory limit.
    :rtype: MeasuredPoint
    """
    return MeasuredPoint(
        coded, (("tps", tps), ("vram", vram)), 1, vram <= 6500
    )


def test_runs_at_one_point_are_averaged() -> None:
    """
    Check that repeated runs of one point become one mean.

    :returns: None; a pass means two points, the first with the mean of
        its two runs and a run count of 2.
    :rtype: None
    """
    records = (
        record((1.0,), 10.0, 6000),
        record((-1.0,), 8.0, 5000),
        record((1.0,), 12.0, 6200),
    )
    points = measured_points(records, LIMITS)
    assert [p.coded for p in points] == [(1.0,), (-1.0,)]
    assert points[0].runs == 2
    assert dict(points[0].means) == {"tps": 11.0, "vram": 6100.0}


def test_unusable_baseline_and_best_runs_are_left_out() -> None:
    """
    Check which runs count.

    :returns: None; a pass means failed, dirty, baseline and best runs
        give no point.
    :rtype: None
    """
    records = (
        record((1.0,), 10.0, 6000, status=RunStatus.FAILED),
        record((1.0,), 10.0, 6000, status=RunStatus.DIRTY),
        record((0.0,), 10.0, 6000, kind=RunKind.BASELINE),
        record((1.0,), 10.0, 6000, kind=RunKind.BEST),
    )
    assert measured_points(records, LIMITS) == ()


def test_centers_count_as_points() -> None:
    """
    Check that a center point is listed.

    :returns: None; a pass means one point at the center.
    :rtype: None
    """
    records = (record((0.0,), 9.0, 5500, kind=RunKind.CENTER),)
    assert len(measured_points(records, LIMITS)) == 1


def test_limit_flag_follows_the_means() -> None:
    """
    Check the within-limits flag.

    :returns: None; a pass means a mean over the bound is flagged out.
    :rtype: None
    """
    records = (
        record((1.0,), 10.0, 7000),
        record((-1.0,), 8.0, 5000),
    )
    points = measured_points(records, LIMITS)
    assert [p.within_limits for p in points] == [False, True]


def test_best_measured_ignores_points_over_the_limits() -> None:
    """
    Check that the fastest point over a limit is not chosen.

    :returns: None; a pass means the best of the points within limits.
    :rtype: None
    """
    points = (point(20, 7000, (1.0,)), point(12, 6000, (-1.0,)))
    assert best_measured(points, OBJECTIVE) == points[1]


def test_best_measured_minimize() -> None:
    """
    Check the minimize direction.

    :returns: None; a pass means the smallest mean wins.
    :rtype: None
    """
    points = (point(20, 6000, (1.0,)), point(12, 6100, (-1.0,)))
    goal = Objective("tps", Goal.MINIMIZE, LIMITS)
    assert best_measured(points, goal) == points[1]


def test_best_measured_none_when_nothing_fits() -> None:
    """
    Check the answer when every point breaks a limit.

    :returns: None; a pass means None.
    :rtype: None
    """
    assert best_measured((point(20, 9000),), OBJECTIVE) is None


def test_pareto_keeps_non_dominated_points() -> None:
    """
    Check the front for speed up and memory down.

    :returns: None; a pass means the dominated point is dropped and the
        two trade-off points stay in input order.
    :rtype: None
    """
    fast = point(20, 6400, (1.0,))
    lean = point(12, 5000, (-1.0,))
    worse = point(11, 6000, (0.0,))
    goals = (("tps", Goal.MAXIMIZE), ("vram", Goal.MINIMIZE))
    assert pareto_front((fast, lean, worse), goals) == (fast, lean)


def test_pareto_keeps_equal_points() -> None:
    """
    Check that two equal points do not remove each other.

    :returns: None; a pass means both stay.
    :rtype: None
    """
    one = point(10, 6000, (1.0,))
    two = point(10, 6000, (-1.0,))
    goals = (("tps", Goal.MAXIMIZE), ("vram", Goal.MINIMIZE))
    assert pareto_front((one, two), goals) == (one, two)


def test_response_mean_averages_a_response() -> None:
    """
    Check the mean over records and the missing case.

    :returns: None; a pass means the mean, and None for an unknown name.
    :rtype: None
    """
    records = (record((1.0,), 10.0, 1), record((1.0,), 14.0, 1))
    assert response_mean(records, "tps") == pytest.approx(12.0)
    assert response_mean(records, "zzz") is None


def test_a_missing_limit_response_fails_the_limit() -> None:
    """
    A point whose runs lack the limited response is not within limits.

    :returns: None; a pass means within_limits is False.
    :rtype: None
    """
    bare = replace(record((1.0,), 10.0, 1.0), responses=(("tps", 10.0),))
    found = measured_points((bare,), LIMITS)
    assert found[0].within_limits is False
    assert measured_points((bare,), ())[0].within_limits is True


def test_a_point_better_on_one_response_and_equal_on_the_other_wins() -> None:
    """
    Equal on one goal and better on another removes the weaker point.

    :returns: None; a pass means only the leaner point stays.
    :rtype: None
    """
    lean = point(10, 5000, (1.0,))
    fat = point(10, 6000, (-1.0,))
    goals = (("tps", Goal.MAXIMIZE), ("vram", Goal.MINIMIZE))
    assert pareto_front((fat, lean), goals) == (lean,)
    assert pareto_front((lean, fat), goals) == (lean,)


def test_pareto_leaves_out_a_point_missing_a_goal_response() -> None:
    """
    A point without a listed response is not listed.

    :returns: None; a pass means it is left out and does not remove others.
    :rtype: None
    """
    complete = point(10, 6000, (1.0,))
    partial = MeasuredPoint((0.0,), (("tps", 99.0),), 1, True)
    goals = (("tps", Goal.MAXIMIZE), ("vram", Goal.MINIMIZE))
    assert pareto_front((complete, partial), goals) == (complete,)


def test_best_measured_takes_the_first_on_a_tie() -> None:
    """
    Two equal points give the first one.

    :returns: None; a pass means the first coded point is chosen.
    :rtype: None
    """
    one = point(10, 6000, (1.0,))
    two = point(10, 6000, (-1.0,))
    assert best_measured((one, two), OBJECTIVE) == one
    assert best_measured((two, one), OBJECTIVE) == two


def test_best_measured_skips_a_point_without_the_objective() -> None:
    """
    A point that lacks the objective response is not eligible.

    :returns: None; a pass means the other point is chosen, and None when
        it is the only one.
    :rtype: None
    """
    blank = MeasuredPoint((0.0,), (("vram", 100.0),), 1, True)
    real = point(5, 6000, (1.0,))
    assert best_measured((blank, real), OBJECTIVE) == real
    assert best_measured((blank,), OBJECTIVE) is None


def test_best_measured_maximize_takes_the_higher_value() -> None:
    """
    A maximize objective picks the larger mean among eligible points.

    :returns: None; a pass means the faster point wins in either order.
    :rtype: None
    """
    slow = point(5, 6000, (1.0,))
    fast = point(9, 6100, (-1.0,))
    assert best_measured((slow, fast), OBJECTIVE) == fast
    assert best_measured((fast, slow), OBJECTIVE) == fast
