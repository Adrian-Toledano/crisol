"""Tests for the residuals against run order and the drift flag.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning import residuals as residuals_module
from crisol.application.tuning.fit import LinearFit, fit_linear
from crisol.application.tuning.residuals import residuals_against_order
from tests.unit.application.tuning.analysis_support import (
    corners,
    make_plan,
    make_records,
)

NAMES_AB = ("a", "b")
FLAT_CELLS = [10.0, 20.0, 14.0, 30.0]


def fit_with(residuals: list[float]) -> LinearFit:
    """
    Build a fit that carries chosen residuals for orders 1, 2, 3 and so on.

    :param list[float] residuals: The residuals in run order.
    :returns: A fit with no terms and those residuals.
    :rtype: LinearFit
    """
    return LinearFit(
        response="tps",
        terms=(),
        estimates=(),
        inverse_diag=(),
        residuals=tuple((i + 1, r) for i, r in enumerate(residuals)),
        used=(),
    )


def test_a_perfect_trend_has_slope_one_and_is_drift() -> None:
    """
    Residuals that grow by one per run are a trend.

    :returns: None. A pass means slope 1, drift True and the points kept
        in run order.
    :rtype: None
    """
    result = residuals_against_order(fit_with([-2.0, -1.0, 0.0, 1.0, 2.0]))
    assert result is not None
    assert result.slope == pytest.approx(1.0)
    assert result.drift
    assert result.points[0] == (1, -2.0)


def test_scattered_residuals_are_not_drift() -> None:
    """
    A small slope inside the noise is not flagged.

    :returns: None. A pass means slope -0.2 as worked by hand (t of -0.58
        against 3.18 for 3 degrees) and drift False.
    :rtype: None
    """
    result = residuals_against_order(fit_with([1.0, -1.0, 1.0, -1.0, 0.0]))
    assert result is not None
    assert result.slope == pytest.approx(-0.2)
    assert not result.drift


def test_zero_residuals_are_flat() -> None:
    """
    A perfect fit has no trend.

    :returns: None. A pass means slope 0 and drift False.
    :rtype: None
    """
    result = residuals_against_order(fit_with([0.0, 0.0, 0.0, 0.0]))
    assert result is not None
    assert result.slope == 0.0
    assert not result.drift


def test_too_few_points_give_no_result() -> None:
    """
    Two points always fit a line, so nothing is said.

    :returns: None. A pass means None for two residuals.
    :rtype: None
    """
    assert residuals_against_order(fit_with([1.0, -1.0])) is None


def test_residuals_of_a_real_fit_carry_the_response_name() -> None:
    """
    The result is built from a fit of run records.

    :returns: None. A pass means a later replicate that reads 12 higher
        gives a positive slope, drift, and the response name.
    :rtype: None
    """
    values = FLAT_CELLS + [v + 12.0 for v in FLAT_CELLS]
    records = make_records(corners(2) + corners(2), values)
    plan = make_plan(NAMES_AB, records)
    result = residuals_against_order(fit_linear(plan, records, "tps"))
    assert result is not None
    assert result.response == "tps"
    assert result.slope > 0
    assert result.drift


def test_a_falling_trend_is_drift() -> None:
    """
    Residuals that fall by one per run are a trend.

    :returns: None. A pass means slope -1 and drift True.
    :rtype: None
    """
    result = residuals_against_order(fit_with([2.0, 1.0, 0.0, -1.0, -2.0]))
    assert result is not None
    assert result.slope == pytest.approx(-1.0)
    assert result.drift


def test_three_points_are_enough_and_judged_on_one_degree() -> None:
    """
    Three residuals give a result with one degree of freedom.

    :returns: None. A pass means slope 1 and no drift: t of 3.46 is below
        12.706 for one degree, worked by hand.
    :rtype: None
    """
    result = residuals_against_order(fit_with([0.0, 1.5, 2.0]))
    assert result is not None
    assert result.slope == pytest.approx(1.0)
    assert not result.drift


def test_drift_at_exactly_the_table_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A slope ratio equal to the table value counts as drift.

    :param pytest.MonkeyPatch monkeypatch: Pins the table value.
    :returns: None. A pass means drift at equality and none above it.
    :rtype: None
    """
    slope, (error, _) = residuals_module.line_slope(
        [1.0, 2.0, 3.0], [0.0, 1.5, 2.0]
    )
    edge = abs(slope / error)
    fit = fit_with([0.0, 1.5, 2.0])
    monkeypatch.setattr(residuals_module, "t_critical", lambda _df: edge)
    at_edge = residuals_against_order(fit)
    monkeypatch.setattr(residuals_module, "t_critical", lambda _df: edge + 0.1)
    above = residuals_against_order(fit)
    assert at_edge is not None
    assert above is not None
    assert at_edge.drift
    assert not above.drift


def test_points_are_sorted_by_run_order() -> None:
    """
    Residuals given out of order come back in run order.

    :returns: None. A pass means the points are ascending by order.
    :rtype: None
    """
    fit = fit_with([0.0, 0.0, 0.0])
    shuffled = LinearFit(
        response=fit.response,
        terms=fit.terms,
        estimates=fit.estimates,
        inverse_diag=fit.inverse_diag,
        residuals=((3, 0.5), (1, -0.5), (2, 0.0)),
        used=fit.used,
    )
    result = residuals_against_order(shuffled)
    assert result is not None
    assert result.points == ((1, -0.5), (2, 0.0), (3, 0.5))


def test_line_slope_matches_the_hand_computation() -> None:
    """
    Slope and its error for four points that do not average to zero.

    :returns: None. A pass means slope 0.6, standard error sqrt(0.32) and
        2 degrees for orders 1 to 4 and values 2, 1, 4, 3.
    :rtype: None
    """
    slope, (error, df) = residuals_module.line_slope(
        [1.0, 2.0, 3.0, 4.0], [2.0, 1.0, 4.0, 3.0]
    )
    assert slope == pytest.approx(0.6)
    assert error == pytest.approx(0.32**0.5)
    assert df == 2


def test_the_flat_cut_is_exact_at_the_floor() -> None:
    """
    A line with no scatter is a trend only when its slope exceeds 1e-12.

    :returns: None. A pass means a slope of exactly 1e-12 is no trend, a
        slope of 2e-12 with an error of exactly 1e-12 is one, and a
        slope that is large against a real error needs the table value.
    :rtype: None
    """
    assert not residuals_module.is_trend(1e-12, (1e-13, 3))
    assert residuals_module.is_trend(2e-12, (1e-12, 3))
    assert residuals_module.is_trend(2.0, (1e-13, 3))
    assert not residuals_module.is_trend(2.0, (1.0, 3))
