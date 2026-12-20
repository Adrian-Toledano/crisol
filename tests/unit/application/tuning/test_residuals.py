"""Tests for the residuals against run order and the drift flag.

The file is ordered constants, helpers, then tests.
"""

import pytest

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
