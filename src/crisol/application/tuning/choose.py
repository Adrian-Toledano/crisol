"""Choose the best corner of the factor box within the limits.

The rule (plan, "Choose-the-best rule"): keep the corners whose predicted
responses meet every limit, take the best predicted objective, break ties
by the fewest changes from the baseline, and answer "no gain" when the
gain is under the noise bar. The corners passed in are already the ones
that pass the validity checks.

The file is ordered constants, functions.
"""

import math

from crisol.application.tuning.predict import predict
from crisol.domain.tuning import Comparator, Goal, Limit, Objective
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    CurvatureTest,
    FittedModel,
    Prediction,
    Residuals,
)

TIE_TOLERANCE = 1e-9


def choose_best(
    models: tuple[FittedModel, ...],
    factor_names: tuple[str, ...],
    objective: Objective,
    corners: tuple[tuple[float, ...], ...],
    baseline_coded: tuple[float, ...],
    baseline_value: float,
    curvature: tuple[CurvatureTest, ...] = (),
    residuals: tuple[Residuals, ...] = (),
) -> Choice:
    """
    Pick the best corner that meets every limit.

    :param tuple[FittedModel, ...] models: One model per response; it
        must cover the objective and every limit.
    :param tuple[str, ...] factor_names: The factor names, in the order
        of every coded point.
    :param Objective objective: What to optimize and the limits.
    :param tuple[tuple[float, ...], ...] corners: The valid corners.
    :param tuple[float, ...] baseline_coded: The baseline as a coded
        point, used to count changes.
    :param float baseline_value: The baseline's measured objective value.
    :param tuple[CurvatureTest, ...] curvature: The curvature tests, for
        warnings.
    :param tuple[Residuals, ...] residuals: The residuals, for warnings.
    :returns: The conclusion.
    :rtype: Choice
    :raises ValueError: If a needed response has no model.
    """
    by_name = {model.response: model for model in models}
    check_models(by_name, objective)
    candidates = tuple(
        build_candidate(models, factor_names, corner, baseline_coded)
        for corner in corners
    )
    feasible = tuple(
        candidate
        for candidate in candidates
        if meets_limits(candidate, objective.limits)
    )
    notes = warning_notes(curvature, residuals)
    if not feasible:
        return Choice(ChoiceOutcome.NONE_FEASIBLE, None, None, None, notes)
    best = best_candidate(feasible, objective)
    model = by_name[objective.response]
    edges = edge_notes(best, factor_names, model, objective.goal)
    return conclude(best, model, objective, baseline_value, notes + edges)


def check_models(
    by_name: dict[str, FittedModel], objective: Objective
) -> None:
    """
    Check that the objective and every limit have a model.

    :param dict[str, FittedModel] by_name: The models by response.
    :param Objective objective: The objective.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: If a response has no model.
    """
    limited = tuple(limit.response for limit in objective.limits)
    needed = (objective.response, *limited)
    for name in needed:
        if name not in by_name:
            raise ValueError(f"no model for response {name!r}")


def build_candidate(
    models: tuple[FittedModel, ...],
    factor_names: tuple[str, ...],
    corner: tuple[float, ...],
    baseline_coded: tuple[float, ...],
) -> Candidate:
    """
    Predict every response at a corner.

    :param tuple[FittedModel, ...] models: The models.
    :param tuple[str, ...] factor_names: The factor names.
    :param tuple[float, ...] corner: The coded corner.
    :param tuple[float, ...] baseline_coded: The baseline point.
    :returns: The candidate; `tight` is set later by the limit check.
    :rtype: Candidate
    """
    predictions = tuple(
        predict(model, factor_names, corner) for model in models
    )
    changes = sum(
        1
        for value, base in zip(corner, baseline_coded, strict=True)
        if value != base
    )
    return Candidate(corner, predictions, False, changes)


def meets_limits(candidate: Candidate, limits: tuple[Limit, ...]) -> bool:
    """
    Check the predicted values against the limits.

    :param Candidate candidate: The candidate.
    :param tuple[Limit, ...] limits: The limits.
    :returns: True when every predicted value is on the allowed side.
    :rtype: bool
    """
    by_name = {p.response: p for p in candidate.predictions}
    return all(
        allowed(by_name[limit.response].value, limit) for limit in limits
    )


def allowed(value: float, limit: Limit) -> bool:
    """
    Check one value against one limit.

    :param float value: The value.
    :param Limit limit: The limit.
    :returns: True when the value is on the allowed side, bound included.
    :rtype: bool
    """
    if limit.comparator is Comparator.LE:
        return value <= limit.bound
    return value >= limit.bound


def crosses(prediction: Prediction, limit: Limit) -> bool:
    """
    Check whether a prediction interval reaches the forbidden side.

    :param Prediction prediction: The prediction.
    :param Limit limit: The limit.
    :returns: True when either end of the interval breaks the limit.
    :rtype: bool
    """
    return not (
        allowed(prediction.low, limit) and allowed(prediction.high, limit)
    )


def best_candidate(
    feasible: tuple[Candidate, ...], objective: Objective
) -> Candidate:
    """
    Take the best objective, the fewest changes on ties.

    :param tuple[Candidate, ...] feasible: One or more candidates.
    :param Objective objective: The objective.
    :returns: The best candidate, marked tight when an interval crosses a
        limit.
    :rtype: Candidate
    """
    top = max(signed(c, objective) for c in feasible)
    tied = tuple(
        c
        for c in feasible
        if math.isclose(signed(c, objective), top, rel_tol=TIE_TOLERANCE)
    )
    best = min(tied, key=lambda c: c.changes)
    return mark_tight(best, objective.limits)


def signed(candidate: Candidate, objective: Objective) -> float:
    """
    Read the objective value so that higher is always better.

    :param Candidate candidate: The candidate.
    :param Objective objective: The objective.
    :returns: The predicted value, negated for a minimize goal.
    :rtype: float
    """
    for prediction in candidate.predictions:
        if prediction.response == objective.response:
            return sign(objective.goal) * prediction.value
    raise ValueError(f"no prediction for {objective.response!r}")


def sign(goal: Goal) -> float:
    """
    Give the direction of a goal.

    :param Goal goal: The goal.
    :returns: 1 to maximize, -1 to minimize.
    :rtype: float
    """
    return 1.0 if goal is Goal.MAXIMIZE else -1.0


def mark_tight(candidate: Candidate, limits: tuple[Limit, ...]) -> Candidate:
    """
    Flag a candidate whose interval crosses a limit.

    :param Candidate candidate: The candidate.
    :param tuple[Limit, ...] limits: The limits.
    :returns: The candidate with `tight` set.
    :rtype: Candidate
    """
    by_name = {p.response: p for p in candidate.predictions}
    tight = any(crosses(by_name[limit.response], limit) for limit in limits)
    return Candidate(
        candidate.coded, candidate.predictions, tight, candidate.changes
    )


def conclude(
    best: Candidate,
    objective_model: FittedModel,
    objective: Objective,
    baseline_value: float,
    notes: tuple[str, ...],
) -> Choice:
    """
    Compare the best candidate's gain with the noise bar.

    :param Candidate best: The best feasible candidate.
    :param FittedModel objective_model: The model of the objective.
    :param Objective objective: The objective.
    :param float baseline_value: The baseline's objective value.
    :param tuple[str, ...] notes: The warnings.
    :returns: BEST, or NO_GAIN when the gain is not above the bar.
    :rtype: Choice
    """
    direction = sign(objective.goal)
    gain = signed(best, objective) - direction * baseline_value
    bar = objective_model.effect_bar
    if gain <= (bar or 0.0):
        return Choice(ChoiceOutcome.NO_GAIN, None, gain, bar, notes)
    return Choice(ChoiceOutcome.BEST, best, gain, bar, notes)


def warning_notes(
    curvature: tuple[CurvatureTest, ...],
    residuals: tuple[Residuals, ...],
) -> tuple[str, ...]:
    """
    Write the curvature and drift warnings.

    :param tuple[CurvatureTest, ...] curvature: The curvature tests.
    :param tuple[Residuals, ...] residuals: The residuals.
    :returns: One line per detected problem, for every response.
    :rtype: tuple[str, ...]
    """
    notes: list[str] = []
    for test in curvature:
        if test.significant:
            notes.append(
                f"curvature detected in {test.response}: a straight line "
                "may miss the best setting inside the range"
            )
    for trend in residuals:
        if trend.drift:
            notes.append(
                f"drift with run order in {trend.response}: the GPU may "
                "have warmed up during the experiment"
            )
    return tuple(notes)


def edge_notes(
    best: Candidate,
    factor_names: tuple[str, ...],
    model: FittedModel,
    goal: Goal,
) -> tuple[str, ...]:
    """
    Warn about a factor that sits at the edge of its range for a gain.

    :param Candidate best: The best candidate.
    :param tuple[str, ...] factor_names: The factor names.
    :param FittedModel model: The objective's model.
    :param Goal goal: The objective's goal.
    :returns: One line per factor whose kept main effect pushes it
        further outward.
    :rtype: tuple[str, ...]
    """
    effects = {c.term: c.estimate for c in model.coefficients if c.kept}
    notes = []
    for name, value in zip(factor_names, best.coded, strict=True):
        pushes = sign(goal) * effects.get(name, 0.0) * value
        if abs(value) == 1.0 and pushes > 0:
            notes.append(
                f"factor {name} is at the edge of its range: a better "
                "value may lie beyond it"
            )
    return tuple(notes)
