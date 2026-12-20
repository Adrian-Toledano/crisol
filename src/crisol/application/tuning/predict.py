"""Predict a response, with its interval, at a coded point.

The design is orthogonal, so the coefficients are uncorrelated and the
variance of the fitted mean at a point is the sum of each kept term's
variance times the square of its coded value. A new run adds the pure
error variance. The interval uses Student's t at 95 percent with the pure
error degrees of freedom, read from the exact table of
`error.t_critical`. With no pure error the interval is unbounded:
"unknown" is never shown as "exact".

The file is ordered constants, functions.
"""

import math

from crisol.application.tuning.error import t_critical
from crisol.domain.tuning_runs import FittedModel, Prediction

INTERCEPT = "intercept"
BLOCK = "block"
INTERACTION_SEPARATOR = "*"


def predict(
    model: FittedModel,
    factor_names: tuple[str, ...],
    coded: tuple[float, ...],
) -> Prediction:
    """
    Predict the response at a coded point.

    The block term is taken at zero (the average over blocks) and dropped
    terms add nothing.

    :param FittedModel model: The fitted model of the response.
    :param tuple[str, ...] factor_names: The factor names, in the order of
        `coded`.
    :param tuple[float, ...] coded: The coded point.
    :returns: The value with its 95 percent prediction interval.
    :rtype: Prediction
    :raises ValueError: If `coded` does not match the factors or a term
        names an unknown factor.
    """
    if len(coded) != len(factor_names):
        raise ValueError("coded must have one value per factor")
    point = dict(zip(factor_names, coded, strict=True))
    value = 0.0
    variance = 0.0
    for coefficient in model.coefficients:
        if not coefficient.kept or coefficient.term == BLOCK:
            continue
        x = term_value(coefficient.term, point)
        value += coefficient.estimate * x
        variance += ((coefficient.std_error or 0.0) * x) ** 2
    half = half_width(model, variance)
    return Prediction(model.response, value, value - half, value + half)


def term_value(term: str, point: dict[str, float]) -> float:
    """
    Compute the coded value of a term at a point.

    :param str term: `"intercept"`, a factor or an interaction `"a*b"`.
    :param dict[str, float] point: The coded value of each factor.
    :returns: 1 for the intercept, else the product of the factors.
    :rtype: float
    :raises ValueError: If the term names an unknown factor.
    """
    if term == INTERCEPT:
        return 1.0
    product = 1.0
    for name in term.split(INTERACTION_SEPARATOR):
        if name not in point:
            raise ValueError(f"term {term!r} names an unknown factor")
        product *= point[name]
    return product


def half_width(model: FittedModel, mean_variance: float) -> float:
    """
    Compute the half width of the prediction interval.

    :param FittedModel model: The fitted model.
    :param float mean_variance: The variance of the fitted mean.
    :returns: The half width, infinite without a pure error estimate.
    :rtype: float
    """
    if model.pure_error_sd is None or model.pure_error_df < 1:
        return math.inf
    total = model.pure_error_sd**2 + mean_variance
    return t_critical(model.pure_error_df) * math.sqrt(total)
