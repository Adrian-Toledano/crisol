"""Tests for choosing the best corner within limits.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.choose import (
    allowed,
    best_candidate,
    build_candidate,
    choose_best,
    conclude,
    crosses,
    edge_notes,
    mark_tight,
    warning_notes,
)
from crisol.domain.tuning import Comparator, Goal, Limit, Objective
from crisol.domain.tuning_runs import (
    Candidate,
    ChoiceOutcome,
    Coefficient,
    CurvatureTest,
    FittedModel,
    Prediction,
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


def prediction(
    response: str,
    value: float,
    low: float | None = None,
    high: float | None = None,
) -> Prediction:
    """
    Build a prediction, with a point interval by default.

    :param str response: The response name.
    :param float value: The value.
    :param float | None low: The low end, `value` when omitted.
    :param float | None high: The high end, `value` when omitted.
    :returns: The prediction.
    :rtype: Prediction
    """
    return Prediction(
        response,
        value,
        value if low is None else low,
        value if high is None else high,
    )


def candidate(
    coded: tuple[float, ...],
    predictions: tuple[Prediction, ...],
    changes: int = 0,
) -> Candidate:
    """
    Build a candidate that is not tight.

    :param tuple[float, ...] coded: The coded point.
    :param tuple[Prediction, ...] predictions: Its predictions.
    :param int changes: The number of changes from the baseline.
    :returns: The candidate.
    :rtype: Candidate
    """
    return Candidate(coded, predictions, False, changes)


@pytest.mark.parametrize(
    ("comparator", "value", "expected"),
    [
        (Comparator.LE, 7000.0, True),
        (Comparator.LE, 7000.1, False),
        (Comparator.LE, 6999.9, True),
        (Comparator.GE, 7000.0, True),
        (Comparator.GE, 6999.9, False),
        (Comparator.GE, 7000.1, True),
    ],
)
def test_a_value_on_the_bound_is_allowed(
    comparator: Comparator, value: float, expected: bool
) -> None:
    """
    The bound itself is on the allowed side for both comparators.

    :param Comparator comparator: The comparator.
    :param float value: The value.
    :param bool expected: Whether it is allowed.
    :returns: None. A pass means each side of the bound is judged right.
    :rtype: None
    """
    limit = Limit("vram", comparator, 7000.0)
    assert allowed(value, limit) is expected


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (6900.0, 7100.0, True),
        (7100.0, 7200.0, True),
        (7000.0, 7000.0, False),
        (6000.0, 7000.0, False),
    ],
)
def test_an_interval_crosses_when_one_end_breaks_the_limit(
    low: float, high: float, expected: bool
) -> None:
    """
    Either end past the bound counts; the bound itself does not.

    :param float low: The low end.
    :param float high: The high end.
    :param bool expected: Whether the interval crosses.
    :returns: None. A pass means only the high side crossing is caught.
    :rtype: None
    """
    limit = Limit("vram", Comparator.LE, 7000.0)
    middle = (low + high) / 2
    assert crosses(prediction("vram", middle, low, high), limit) is expected


def test_a_value_on_the_bound_makes_the_corner_feasible() -> None:
    """
    A predicted value equal to the limit passes the limit check.

    :returns: None. A pass means a=+1 (memory exactly 6800) is chosen at a
        bound of 6800 and is cut at 6799.
    :rtype: None
    """
    on_bound = choose_best(
        models(), FACTORS, objective(6800.0), CORNERS, BASELINE, 16.0
    )
    below = choose_best(
        models(), FACTORS, objective(6799.0), CORNERS, BASELINE, 16.0
    )
    assert on_bound.candidate is not None
    assert on_bound.candidate.coded == (1.0, 1.0)
    assert below.candidate is not None
    assert below.candidate.coded == (-1.0, 1.0)


def test_one_crossing_limit_among_several_makes_the_choice_tight() -> None:
    """
    Only one of two limits has an interval across its bound.

    :returns: None. A pass means tight is True, and False when neither
        crosses.
    :rtype: None
    """
    limits = (
        Limit("tps", Comparator.GE, 10.0),
        Limit("vram", Comparator.LE, 7000.0),
    )
    safe = candidate(
        (1.0,),
        (prediction("tps", 20.0, 19.0, 21.0), prediction("vram", 6000.0)),
    )
    risky = candidate(
        (1.0,),
        (
            prediction("tps", 20.0, 19.0, 21.0),
            prediction("vram", 6900.0, 6800.0, 7100.0),
        ),
    )
    assert not mark_tight(safe, limits).tight
    assert mark_tight(risky, limits).tight
    swapped = (limits[1], limits[0])
    assert mark_tight(risky, swapped).tight


def test_a_low_side_only_crossing_is_tight() -> None:
    """
    A GE limit crossed only by the low end of the interval is tight.

    :returns: None. A pass means tight is True.
    :rtype: None
    """
    limit = Limit("tps", Comparator.GE, 10.0)
    low_only = candidate((1.0,), (prediction("tps", 12.0, 9.0, 15.0),))
    assert mark_tight(low_only, (limit,)).tight


def test_a_near_tie_goes_to_the_fewest_changes() -> None:
    """
    Values within 1e-9 relative are tied; a bigger gap is not.

    :returns: None. A pass means the near tie picks the fewer changes and
        a 1e-6 gap picks the higher value.
    :rtype: None
    """
    goal = Objective("tps", Goal.MAXIMIZE)
    many = candidate((1.0, 1.0), (prediction("tps", 20.0 + 1e-9),), 2)
    few = candidate((-1.0, 1.0), (prediction("tps", 20.0),), 1)
    assert best_candidate((many, few), goal).coded == (-1.0, 1.0)
    far = candidate((1.0, 1.0), (prediction("tps", 20.0 + 1e-5),), 2)
    assert best_candidate((far, few), goal).coded == (1.0, 1.0)


def test_the_gain_must_be_above_the_bar_not_equal() -> None:
    """
    A gain equal to the bar is no gain; a hair above it is a gain.

    :returns: None. A pass means NO_GAIN at equality and BEST above it.
    :rtype: None
    """
    goal = Objective("tps", Goal.MAXIMIZE)
    model = fitted("tps", (coef("intercept", 20),), bar=2.0)
    best = candidate((1.0,), (prediction("tps", 18.0),))
    equal = conclude(best, model, goal, 16.0, ())
    above = conclude(best, model, goal, 15.99, ())
    assert equal.outcome is ChoiceOutcome.NO_GAIN
    assert equal.gain == pytest.approx(2.0)
    assert above.outcome is ChoiceOutcome.BEST


def test_a_zero_gain_without_a_bar_is_no_gain() -> None:
    """
    With no bar, a gain of exactly zero still does not count.

    :returns: None. A pass means NO_GAIN at 0 and BEST at a hair above.
    :rtype: None
    """
    goal = Objective("tps", Goal.MAXIMIZE)
    model = fitted("tps", (coef("intercept", 20),), bar=None)
    best = candidate((1.0,), (prediction("tps", 16.0),))
    assert conclude(best, model, goal, 16.0, ()).outcome is (
        ChoiceOutcome.NO_GAIN
    )
    assert conclude(best, model, goal, 15.5, ()).outcome is (
        ChoiceOutcome.BEST
    )


def test_warnings_are_given_only_for_significant_curvature_and_drift() -> None:
    """
    Quiet tests add no note; each loud one adds one line naming it.

    :returns: None. A pass means no note for quiet tests and one each for
        loud ones, with the response named.
    :rtype: None
    """
    quiet_curve = CurvatureTest("tps", 1.0, 1.0, 0.0, 0.1, False, False)
    loud_curve = CurvatureTest("vram", 1.0, 2.0, -1.0, 9.0, True, False)
    quiet_drift = Residuals("tps", (), 0.0, False)
    loud_drift = Residuals("vram", (), 1.0, True)
    assert warning_notes((quiet_curve,), (quiet_drift,)) == ()
    notes = warning_notes((quiet_curve, loud_curve), (quiet_drift, loud_drift))
    assert len(notes) == 2
    assert "curvature" in notes[0]
    assert "vram" in notes[0]
    assert "drift" in notes[1]
    assert "vram" in notes[1]


def test_edge_notes_need_a_kept_push_at_an_edge() -> None:
    """
    A factor is flagged only at +-1, with a kept effect that pushes out.

    :returns: None. A pass means a flagged a at the edge, nothing for a
        dropped term, a zero push, an interior value or a push inward.
    :rtype: None
    """
    model = fitted("tps", (coef("a", 3.0), coef("b", 2.0, kept=False)))
    names = ("a", "b")
    flagged = edge_notes(
        candidate((1.0, 1.0), ()), names, model, Goal.MAXIMIZE
    )
    assert len(flagged) == 1
    assert "a" in flagged[0]
    inward = edge_notes(
        candidate((-1.0, 1.0), ()), names, model, Goal.MAXIMIZE
    )
    assert inward == ()
    interior = edge_notes(
        candidate((0.5, 0.0), ()), names, model, Goal.MAXIMIZE
    )
    assert interior == ()
    minimize = edge_notes(
        candidate((-1.0, 1.0), ()), names, model, Goal.MINIMIZE
    )
    assert len(minimize) == 1
    zero = fitted("tps", (coef("a", 0.0),))
    assert (
        edge_notes(candidate((1.0, 1.0), ()), names, zero, Goal.MAXIMIZE) == ()
    )


def test_a_candidate_is_built_with_its_predictions_not_tight() -> None:
    """
    Predictions and changes are filled in; tightness is decided later.

    :returns: None. A pass means one prediction per model, the changes
        counted against the baseline and tight False.
    :rtype: None
    """
    built = build_candidate(models(), FACTORS, (1.0, -1.0), BASELINE)
    assert [p.response for p in built.predictions] == ["tps", "vram"]
    assert built.changes == 1
    assert built.tight is False
    assert built.coded == (1.0, -1.0)


def test_warnings_are_kept_when_nothing_is_feasible_or_no_gain() -> None:
    """
    The notes reach the answer in both of the no-pick outcomes.

    :returns: None. A pass means the curvature note is in both results.
    :rtype: None
    """
    curve = CurvatureTest("tps", 1.0, 2.0, -1.0, 9.0, True, False)
    none = choose_best(
        models(), FACTORS, objective(1.0), CORNERS, BASELINE, 16.0, (curve,)
    )
    assert none.outcome is ChoiceOutcome.NONE_FEASIBLE
    assert len(none.warnings) == 1
    flat = choose_best(
        models(), FACTORS, objective(), CORNERS, BASELINE, 99.0, (curve,)
    )
    assert flat.outcome is ChoiceOutcome.NO_GAIN
    assert flat.warnings[0].startswith("curvature detected in tps")


def test_the_notes_read_in_full() -> None:
    """
    The three warning texts are the ones the report shows.

    :returns: None. A pass means each note equals its exact text.
    :rtype: None
    """
    curve = CurvatureTest("tps", 1.0, 2.0, -1.0, 9.0, True, False)
    drift = Residuals("tps", (), 1.0, True)
    notes = warning_notes((curve,), (drift,))
    assert notes == (
        "curvature detected in tps: a straight line may miss the best "
        "setting inside the range",
        "drift with run order in tps: the GPU may have warmed up during "
        "the experiment",
    )
    model = fitted("tps", (coef("a", 3.0),))
    edge = edge_notes(candidate((1.0,), ()), ("a",), model, Goal.MAXIMIZE)
    assert edge == (
        "factor a is at the edge of its range: a better value may lie "
        "beyond it",
    )


def test_a_missing_objective_prediction_is_named() -> None:
    """
    Reading the objective from a candidate without it is refused.

    :returns: None. A pass means ValueError names the response.
    :rtype: None
    """
    bare = candidate((1.0,), (prediction("vram", 1.0),))
    with pytest.raises(ValueError, match="'tps'"):
        best_candidate((bare,), Objective("tps", Goal.MAXIMIZE))
