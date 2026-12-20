"""Tests for predicting a response with its interval at a coded point.

The file is ordered constants, helpers, then tests.
"""

import math

import pytest

from crisol.application.tuning.predict import predict, term_value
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


def test_intercept_term_is_one_at_any_point() -> None:
    """
    The intercept column is 1 whatever the factors are.

    :returns: None. A pass means 1 for the intercept and the product for
        an interaction.
    :rtype: None
    """
    point = {"a": 2.0, "b": -3.0}
    assert term_value("intercept", point) == 1.0
    assert term_value("a*b", point) == -6.0
    assert term_value("b", point) == -3.0


def test_interval_at_a_known_point_matches_the_hand_value() -> None:
    """
    Check value and interval at (1, -1, 0).

    :returns: None. A pass means 10 + 2 + 1 - 0.5 = 12.5 and a half width
        of 2.776 * sqrt(0.25 + 4 * 0.01) from the four terms at 1.
    :rtype: None
    """
    result = predict(model(), FACTORS, (1.0, -1.0, 0.0))
    half = 2.776 * math.sqrt(0.5**2 + 4 * 0.1**2)
    assert result.value == pytest.approx(12.5)
    assert result.low == pytest.approx(12.5 - half)
    assert result.high == pytest.approx(12.5 + half)


def test_interval_without_degrees_is_unbounded_even_with_a_sd() -> None:
    """
    A pure error sd with no degrees of freedom gives no bound.

    :returns: None. A pass means infinite ends for 0 degrees and a finite
        interval for 1.
    :rtype: None
    """
    open_ = predict(model(df=0), FACTORS, (1.0, 1.0, 1.0))
    closed = predict(model(df=1), FACTORS, (1.0, 1.0, 1.0))
    assert open_.high == math.inf
    assert closed.high < math.inf
    assert closed.high - closed.value == pytest.approx(
        12.706 * math.sqrt(0.25 + 4 * 0.01)
    )


@pytest.mark.parametrize(
    ("df", "t_value"),
    [(2, 4.303), (12, 2.179), (30, 2.042), (60, 2.000), (120, 1.980)],
)
def test_interval_follows_the_table_row_of_the_degrees(
    df: int, t_value: float
) -> None:
    """
    One half width per table row, checked at a center point.

    :param int df: The pure error degrees.
    :param float t_value: The table value.
    :returns: None. A pass means t times root(sd squared + 0.01).
    :rtype: None
    """
    result = predict(model(df=df), FACTORS, (0.0, 0.0, 0.0))
    half = t_value * math.sqrt(0.25 + 0.01)
    assert result.high - result.value == pytest.approx(half)


def test_a_dropped_term_does_not_stop_the_later_ones() -> None:
    """
    Terms after a dropped one still count.

    :returns: None; a pass means 10 + 3 even though a dropped term comes
        first.
    :rtype: None
    """
    terms = (
        term("intercept", 10.0),
        term("c", 100.0, kept=False),
        term("block", 5.0),
        term("a", 3.0),
    )
    fitted = FittedModel("gen_tps", terms, 0.5, 4, 3, 12, 0.4)
    assert predict(fitted, FACTORS, (1.0, 0.0, 0.0)).value == 13.0


def test_a_term_without_an_error_adds_no_variance() -> None:
    """
    A missing standard error counts as zero, not as one.

    :returns: None; a pass means the half width is t times the pure error
        alone.
    :rtype: None
    """
    fitted = FittedModel(
        "gen_tps", (term("intercept", 10.0, se=None),), 0.5, 4, 3, 12, 0.4
    )
    result = predict(fitted, FACTORS, (0.0, 0.0, 0.0))
    assert result.high - result.value == pytest.approx(2.776 * 0.5)


def test_the_point_length_message_is_exact() -> None:
    """
    The refusal says what is wrong.

    :returns: None; a pass means the whole message matches.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^coded must have one value per"):
        predict(model(), FACTORS, (1.0,))
