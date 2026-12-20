"""Tests for choosing the best corner within limits.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.choose import choose_best
from crisol.domain.tuning import Comparator, Goal, Limit, Objective
from crisol.domain.tuning_runs import (
    ChoiceOutcome,
    Coefficient,
    CurvatureTest,
    FittedModel,
    Residuals,
)

FACTORS = ("a", "b")
CORNERS = ((-1.0, -1.0), (-1.0, 1.0), (1.0, -1.0), (1.0, 1.0))
BASELINE = (-1.0, -1.0)


def coef(term: str, estimate: float, kept: bool = True) -> Coefficient:
    """
    Build a coefficient with a small standard error.

    :param str term: The term name.
    :param float estimate: The estimate.
    :param bool kept: Whether the term is kept.
    :returns: The coefficient.
    :rtype: Coefficient
    """
    return Coefficient(term, estimate, 0.01, None, kept)


def fitted(
    response: str,
    terms: tuple[Coefficient, ...],
    sd: float = 0.01,
    bar: float | None = 0.4,
) -> FittedModel:
    """
    Build a fitted model.

    :param str response: The response name.
    :param tuple[Coefficient, ...] terms: Its coefficients.
    :param float sd: The pure error standard deviation.
    :param float | None bar: The effect bar.
    :returns: The model.
    :rtype: FittedModel
    """
    return FittedModel(response, terms, sd, 4, 3, 12, bar)


def models(vram_sd: float = 0.01) -> tuple[FittedModel, ...]:
    """
    Build the speed and memory models of the examples.

    Speed is 20 + 3a + b; memory is 6000 + 800a.

    :param float vram_sd: The memory model's pure error.
    :returns: The two models.
    :rtype: tuple[FittedModel, ...]
    """
    speed = fitted(
        "tps",
        (coef("intercept", 20), coef("a", 3), coef("b", 1)),
    )
    memory = fitted(
        "vram",
        (coef("intercept", 6000), coef("a", 800), coef("b", 0, False)),
        sd=vram_sd,
        bar=None,
    )
    return (speed, memory)


def objective(
    bound: float = 6500,
    goal: Goal = Goal.MAXIMIZE,
    response: str = "tps",
) -> Objective:
    """
    Build an objective with a memory limit.

    :param float bound: The upper bound of `vram`.
    :param Goal goal: The goal.
    :param str response: The response to optimize.
    :returns: The objective.
    :rtype: Objective
    """
    return Objective(response, goal, (Limit("vram", Comparator.LE, bound),))


def test_best_corner_respects_the_limit() -> None:
    """
    Check the corner with the best speed under the memory limit.

    :returns: None; a pass means a=-1, b=+1 is chosen (a=+1 busts memory),
        one change from the baseline.
    :rtype: None
    """
    result = choose_best(
        models(), FACTORS, objective(), CORNERS, BASELINE, 16.0
    )
    assert result.outcome is ChoiceOutcome.BEST
    assert result.candidate is not None
    assert result.candidate.coded == (-1.0, 1.0)
    assert result.candidate.changes == 1
    assert result.candidate.tight is False
    assert result.gain == pytest.approx(2.0)
    assert result.noise_bar == pytest.approx(0.4)
    assert len(result.candidate.predictions) == 2


def test_no_corner_meets_the_limit() -> None:
    """
    Check the answer when every corner breaks the limit.

    :returns: None; a pass means NONE_FEASIBLE with no candidate.
    :rtype: None
    """
    result = choose_best(
        models(), FACTORS, objective(5000), CORNERS, BASELINE, 16.0
    )
    assert result.outcome is ChoiceOutcome.NONE_FEASIBLE
    assert result.candidate is None
    assert result.gain is None


def test_gain_below_the_noise_bar_keeps_the_current_setting() -> None:
    """
    Check that a gain under the noise bar is not a gain.

    :returns: None; a pass means NO_GAIN with no candidate but the gain
        and the bar reported.
    :rtype: None
    """
    result = choose_best(
        models(), FACTORS, objective(), CORNERS, BASELINE, 17.8
    )
    assert result.outcome is ChoiceOutcome.NO_GAIN
    assert result.candidate is None
    assert result.gain == pytest.approx(0.2)
    assert result.noise_bar == pytest.approx(0.4)


def test_ties_go_to_the_fewest_changes() -> None:
    """
    Check the tie rule when a factor has no effect.

    :returns: None; a pass means the corner that changes one factor beats
        the one that changes two.
    :rtype: None
    """
    flat = fitted(
        "tps",
        (coef("intercept", 20), coef("a", 3), coef("b", 0, False)),
    )
    result = choose_best(
        (flat,),
        FACTORS,
        Objective("tps", Goal.MAXIMIZE),
        CORNERS,
        BASELINE,
        16.0,
    )
    assert result.candidate is not None
    assert result.candidate.coded == (1.0, -1.0)
    assert result.candidate.changes == 1


def test_interval_across_a_limit_marks_the_candidate_tight() -> None:
    """
    Check that an interval that crosses a limit is flagged.

    :returns: None; a pass means the chosen corner is tight.
    :rtype: None
    """
    result = choose_best(
        models(vram_sd=400),
        FACTORS,
        objective(5300),
        CORNERS,
        BASELINE,
        16.0,
    )
    assert result.candidate is not None
    assert result.candidate.coded == (-1.0, 1.0)
    assert result.candidate.tight is True


def test_minimize_picks_the_lowest_value() -> None:
    """
    Check the minimize direction.

    :returns: None; a pass means the lowest-memory corner wins and the gain
        is positive.
    :rtype: None
    """
    both = Objective("vram", Goal.MINIMIZE)
    result = choose_best(models(), FACTORS, both, CORNERS, (1.0, 1.0), 6800)
    assert result.candidate is not None
    assert result.candidate.coded[0] == -1.0
    assert result.gain == pytest.approx(1600.0)


def test_no_noise_estimate_accepts_any_positive_gain() -> None:
    """
    Check the choice when the objective model has no noise bar.

    :returns: None; a pass means BEST with no noise bar.
    :rtype: None
    """
    no_bar = (
        fitted(
            "tps",
            (coef("intercept", 20), coef("a", 3), coef("b", 1)),
            bar=None,
        ),
        models()[1],
    )
    result = choose_best(no_bar, FACTORS, objective(), CORNERS, BASELINE, 17.9)
    assert result.outcome is ChoiceOutcome.BEST
    assert result.noise_bar is None


def test_unmodeled_response_is_refused() -> None:
    """
    Check that a limit with no model raises.

    :returns: None; a pass means ValueError naming the response.
    :rtype: None
    """
    with pytest.raises(ValueError, match="vram"):
        choose_best(
            models()[:1], FACTORS, objective(), CORNERS, BASELINE, 16.0
        )


def test_warns_on_curvature_drift_and_edge() -> None:
    """
    Check the three warnings of the rule.

    :returns: None; a pass means one warning each for curvature, drift
        and the factor b at the edge of its range, none for a.
    :rtype: None
    """
    curved = CurvatureTest("tps", 21.0, 20.0, 1.0, 3.0, True, False)
    drifting = Residuals("tps", ((1, 0.1), (2, 0.2)), 0.1, True)
    result = choose_best(
        models(),
        FACTORS,
        objective(),
        CORNERS,
        BASELINE,
        16.0,
        curvature=(curved,),
        residuals=(drifting,),
    )
    text = " | ".join(result.warnings)
    assert "curvature" in text
    assert "drift" in text
    assert "factor b" in text
    assert "factor a" not in text


def test_no_curvature_or_drift_gives_only_edge_notes() -> None:
    """
    Check that no curvature or drift is reported without evidence.

    :returns: None; a pass means no curvature or drift note appears.
    :rtype: None
    """
    flat = fitted(
        "tps", (coef("intercept", 20), coef("a", 3), coef("b", 0, False))
    )
    result = choose_best(
        (flat,),
        FACTORS,
        Objective("tps", Goal.MAXIMIZE),
        ((1.0, -1.0),),
        (-1.0, -1.0),
        16.0,
    )
    text = " ".join(result.warnings)
    assert "curvature" not in text
    assert "drift" not in text
