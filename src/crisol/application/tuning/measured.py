"""Best measured setting and the Pareto listing.

Both are built from measured means only, never from the model, so the CLI
labels them "measured, not modeled". Only the corner and center runs make
points; baseline and confirmation runs are for comparison.

The file is ordered constants, functions.
"""

from crisol.application.tuning.choose import allowed, sign
from crisol.domain.tuning import Goal, Limit, Objective
from crisol.domain.tuning_runs import MeasuredPoint, RunKind, RunRecord

POINT_KINDS = (RunKind.CORNER, RunKind.CENTER)


def measured_points(
    records: tuple[RunRecord, ...], limits: tuple[Limit, ...]
) -> tuple[MeasuredPoint, ...]:
    """
    Average the usable runs of each design point.

    :param tuple[RunRecord, ...] records: The run records.
    :param tuple[Limit, ...] limits: The limits to flag points by.
    :returns: One point per coded point, in order of first appearance.
    :rtype: tuple[MeasuredPoint, ...]
    """
    groups: dict[tuple[float, ...], list[RunRecord]] = {}
    for run in records:
        if run.usable and run.planned.kind in POINT_KINDS:
            groups.setdefault(run.planned.coded, []).append(run)
    return tuple(
        build_point(coded, tuple(runs), limits)
        for coded, runs in groups.items()
    )


def build_point(
    coded: tuple[float, ...],
    runs: tuple[RunRecord, ...],
    limits: tuple[Limit, ...],
) -> MeasuredPoint:
    """
    Build one measured point from its runs.

    :param tuple[float, ...] coded: The coded point.
    :param tuple[RunRecord, ...] runs: Its usable runs, one or more.
    :param tuple[Limit, ...] limits: The limits.
    :returns: The point with its means and limit flag.
    :rtype: MeasuredPoint
    """
    names = sorted({name for run in runs for name, _ in run.responses})
    means = []
    for name in names:
        mean = response_mean(runs, name)
        if mean is not None:
            means.append((name, mean))
    within = meets(dict(means), limits)
    return MeasuredPoint(coded, tuple(means), len(runs), within)


def response_mean(
    records: tuple[RunRecord, ...], response: str
) -> float | None:
    """
    Average one response over the records that have it.

    :param tuple[RunRecord, ...] records: The records.
    :param str response: The response name.
    :returns: The mean, or None when no record measured it.
    :rtype: float | None
    """
    values = [
        value
        for value in (run.value(response) for run in records)
        if value is not None
    ]
    if not values:
        return None
    return sum(values) / len(values)


def meets(means: dict[str, float], limits: tuple[Limit, ...]) -> bool:
    """
    Check means against limits; a missing response fails its limit.

    :param dict[str, float] means: The mean of each response.
    :param tuple[Limit, ...] limits: The limits.
    :returns: True when every limit has a mean on its allowed side.
    :rtype: bool
    """
    return all(
        limit.response in means and allowed(means[limit.response], limit)
        for limit in limits
    )


def best_measured(
    points: tuple[MeasuredPoint, ...], objective: Objective
) -> MeasuredPoint | None:
    """
    Find the best measured point within the limits.

    :param tuple[MeasuredPoint, ...] points: The measured points.
    :param Objective objective: The objective.
    :returns: The point with the best objective mean among those within
        limits (the first on a tie), or None.
    :rtype: MeasuredPoint | None
    """
    direction = sign(objective.goal)
    eligible = [
        item
        for item in points
        if item.within_limits and objective.response in dict(item.means)
    ]
    if not eligible:
        return None
    return max(
        eligible,
        key=lambda item: direction * dict(item.means)[objective.response],
    )


def pareto_front(
    points: tuple[MeasuredPoint, ...],
    goals: tuple[tuple[str, Goal], ...],
) -> tuple[MeasuredPoint, ...]:
    """
    Keep the points that no other point beats on every listed response.

    :param tuple[MeasuredPoint, ...] points: The measured points.
    :param tuple[tuple[str, Goal], ...] goals: The responses to compare
        and the direction of each.
    :returns: The non-dominated points in input order; a point lacking a
        listed response is left out.
    :rtype: tuple[MeasuredPoint, ...]
    """
    scored = []
    for item in points:
        mine = scores(item, goals)
        if mine is not None:
            scored.append((item, mine))
    return tuple(
        item
        for item, mine in scored
        if not any(dominates(other, mine) for _, other in scored)
    )


def scores(
    item: MeasuredPoint, goals: tuple[tuple[str, Goal], ...]
) -> tuple[float, ...] | None:
    """
    Read a point's means so that higher is always better.

    :param MeasuredPoint item: The point.
    :param tuple[tuple[str, Goal], ...] goals: The responses and goals.
    :returns: One signed value per goal, or None if one is missing.
    :rtype: tuple[float, ...] | None
    """
    means = dict(item.means)
    if any(name not in means for name, _ in goals):
        return None
    return tuple(sign(goal) * means[name] for name, goal in goals)


def dominates(other: tuple[float, ...], mine: tuple[float, ...]) -> bool:
    """
    Check whether `other` is at least as good everywhere and better once.

    :param tuple[float, ...] other: The challenger's scores.
    :param tuple[float, ...] mine: The scores being checked.
    :returns: True when `mine` is dominated.
    :rtype: bool
    """
    pairs = tuple(zip(other, mine, strict=True))
    return all(a >= b for a, b in pairs) and any(a > b for a, b in pairs)
