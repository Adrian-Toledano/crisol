"""Tests for predicting a response with its interval at a coded point.

The file is ordered constants, helpers, then tests.
"""

import math

import pytest

from crisol.application.tuning.predict import predict
from crisol.domain.tuning_runs import Coefficient, FittedModel

FACTORS = ("a", "b", "c")


def term(
    name: str, estimate: float, kept: bool = True, se: float | None = 0.1
) -> Coefficient:
    """
    Build one coefficient.

    :param str name: The term name.
    :param float estimate: The estimate.
    :param bool kept: Whether the term stays in the model.
    :param float | None se: The standard error.
    :returns: The coefficient.
    :rtype: Coefficient
    """
    return Coefficient(name, estimate, se, None, kept)


def model(
    sd: float | None = 0.5, df: int = 4, extra: tuple[Coefficient, ...] = ()
) -> FittedModel:
    """
    Build a model with an intercept, two main effects and one interaction.

    :param float | None sd: The pure error standard deviation.
    :param int df: The pure error degrees of freedom.
    :param tuple[Coefficient, ...] extra: Further terms.
    :returns: The model.
    :rtype: FittedModel
    """
    terms = (
        term("intercept", 10.0),
        term("a", 2.0),
        term("b", -1.0),
        term("a*b", 0.5),
        *extra,
    )
    return FittedModel("gen_tps", terms, sd, df, 3, 12, 0.4)


def test_value_is_the_sum_of_kept_terms() -> None:
    """
    Check the predicted value at a corner.

    :returns: None; a pass means 10 + 2 - 1 + 0.5 is 11.5.
    :rtype: None
    """
    result = predict(model(), FACTORS, (1.0, 1.0, 1.0))
    assert result.value == pytest.approx(11.5)
    assert result.response == "gen_tps"


def test_dropped_and_block_terms_add_nothing() -> None:
    """
    Check that unkept terms and the block term do not move the value.

    :returns: None; a pass means the value stays 11.5.
    :rtype: None
    """
    extra = (term("c", 100.0, kept=False), term("block", 7.0))
    result = predict(model(extra=extra), FACTORS, (1.0, 1.0, 1.0))
    assert result.value == pytest.approx(11.5)


def test_interval_uses_t_and_pure_error() -> None:
    """
    Check the interval half width against the formula.

    :returns: None; a pass means it is t(4 df) times the root of the pure
        error variance plus four coefficient variances.
    :rtype: None
    """
    result = predict(model(), FACTORS, (1.0, 1.0, 1.0))
    half = 2.776 * math.sqrt(0.5**2 + 4 * 0.1**2)
    assert result.high - result.value == pytest.approx(half)
    assert result.value - result.low == pytest.approx(half)


def test_center_point_has_a_narrower_interval() -> None:
    """
    Check that a center point only pays for the intercept's uncertainty.

    :returns: None; a pass means the center interval is narrower than the
        corner one and the value is the intercept.
    :rtype: None
    """
    corner = predict(model(), FACTORS, (1.0, 1.0, 1.0))
    center = predict(model(), FACTORS, (0.0, 0.0, 0.0))
    assert center.value == pytest.approx(10.0)
    assert center.high - center.low < corner.high - corner.low


def test_no_pure_error_gives_an_unbounded_interval() -> None:
    """
    Check that missing noise information is not hidden as zero width.

    :returns: None; a pass means both ends are infinite.
    :rtype: None
    """
    result = predict(model(sd=None, df=0), FACTORS, (1.0, 1.0, 1.0))
    assert result.low == -math.inf
    assert result.high == math.inf


def test_unknown_factor_in_a_term_is_refused() -> None:
    """
    Check that a term naming no factor raises.

    :returns: None; a pass means ValueError.
    :rtype: None
    """
    bad = model(extra=(term("zzz", 1.0),))
    with pytest.raises(ValueError, match="zzz"):
        predict(bad, FACTORS, (1.0, 1.0, 1.0))


def test_wrong_point_length_is_refused() -> None:
    """
    Check that a coded point must match the factors.

    :returns: None; a pass means ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="coded"):
        predict(model(), FACTORS, (1.0, 1.0))


def test_interval_uses_the_exact_t_value() -> None:
    """
    Check that the interval takes the exact table value at 11 degrees.

    :returns: None; a pass means the half width uses 2.201, not the coarse
        2.228 of the df 10 row.
    :rtype: None
    """
    result = predict(model(df=11), FACTORS, (0.0, 0.0, 0.0))
    half = 2.201 * math.sqrt(0.5**2 + 0.1**2)
    assert result.high - result.value == pytest.approx(half)
