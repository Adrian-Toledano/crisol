"""Residuals against run order, with a drift flag.

A residual is the measured value minus the fitted value. If the GPU warms
up during the experiment, residuals trend with run order. The flag is a t
test of the slope of a straight line through the residuals against the
table value, so it needs at least three runs.

The file is ordered constants, then functions.
"""

from math import sqrt

from crisol.application.tuning.error import t_critical
from crisol.application.tuning.fit import LinearFit
from crisol.domain.tuning_runs import Residuals

MIN_POINTS = 3
FLAT = 1e-12


def residuals_against_order(detail: LinearFit) -> Residuals | None:
    """
    Fit a line through the residuals against run order and flag a trend.

    :param LinearFit detail: The fit whose residuals are examined.
    :returns: The points, the slope and the flag, or None with fewer than
        three runs.
    :rtype: Residuals | None
    """
    points = tuple(sorted(detail.residuals))
    if len(points) < MIN_POINTS:
        return None
    orders = [float(order) for order, _ in points]
    values = [value for _, value in points]
    slope, spread = line_slope(orders, values)
    return Residuals(
        response=detail.response,
        points=points,
        slope=slope,
        drift=is_trend(slope, spread),
    )


def line_slope(
    orders: list[float], values: list[float]
) -> tuple[float, tuple[float, int]]:
    """
    Find the least squares slope and the data to judge it by.

    :param list[float] orders: The run orders.
    :param list[float] values: The residuals.
    :returns: The slope and (its standard error, degrees of freedom).
    :rtype: tuple[float, tuple[float, int]]
    """
    count = len(orders)
    mean_x = sum(orders) / count
    mean_y = sum(values) / count
    sxx = sum((x - mean_x) ** 2 for x in orders)
    sxy = sum(
        (x - mean_x) * (y - mean_y)
        for x, y in zip(orders, values, strict=True)
    )
    slope = sxy / sxx
    sse = sum(
        (y - mean_y - slope * (x - mean_x)) ** 2
        for x, y in zip(orders, values, strict=True)
    )
    df = count - 2
    return slope, (sqrt(sse / df / sxx), df)


def is_trend(slope: float, spread: tuple[float, int]) -> bool:
    """
    Compare the slope with its standard error.

    :param float slope: The slope.
    :param tuple[float, int] spread: Its standard error and degrees of
        freedom.
    :returns: True when |slope / error| reaches the table value; a line
        with no scatter is a trend unless it is flat.
    :rtype: bool
    """
    error, df = spread
    if error <= FLAT:
        return abs(slope) > FLAT
    return abs(slope / error) >= t_critical(df)
