"""The confirmation verdict: does the measurement back the prediction.

`tune confirm` runs the best point and the baseline in one block. The
point passes only when the measured means sit inside the prediction
intervals, meet the limits, beat the baseline by more than the noise bar,
and the quality guard shows no loss (plan, "Choose-the-best rule", 6).

The file is ordered constants, functions.
"""

from crisol.application.tuning.choose import allowed, sign
from crisol.application.tuning.measured import response_mean
from crisol.domain.tuning import Objective
from crisol.domain.tuning_runs import ConfirmVerdict, Prediction, RunRecord


def confirm_verdict(
    objective: Objective,
    predictions: tuple[Prediction, ...],
    best_runs: tuple[RunRecord, ...],
    baseline_runs: tuple[RunRecord, ...],
    noise_bar: float | None,
    guard_loss: bool | None,
) -> ConfirmVerdict:
    """
    Judge a confirmation block.

    :param Objective objective: The objective and its limits.
    :param tuple[Prediction, ...] predictions: The predictions at the
        chosen point, one per response.
    :param tuple[RunRecord, ...] best_runs: The runs of the chosen point.
    :param tuple[RunRecord, ...] baseline_runs: The baseline runs of the
        same block.
    :param float | None noise_bar: The smallest gain that counts, or None
        to accept any positive gain.
    :param bool | None guard_loss: Whether the quality guard found a loss,
        or None when it did not run.
    :returns: Passed only when no check failed; one line per failure.
    :rtype: ConfirmVerdict
    """
    best = tuple(run for run in best_runs if run.usable)
    base = tuple(run for run in baseline_runs if run.usable)
    if not best or not base:
        reason = "no usable confirmation or baseline run"
        return ConfirmVerdict(False, (reason,))
    failures = (
        *interval_failures(predictions, best),
        *limit_failures(objective, best),
        *gain_failures(objective, best, base, noise_bar),
        *guard_failures(guard_loss),
    )
    return ConfirmVerdict(not failures, failures)


def interval_failures(
    predictions: tuple[Prediction, ...], best: tuple[RunRecord, ...]
) -> tuple[str, ...]:
    """
    Find the responses whose measured mean left the prediction interval.

    :param tuple[Prediction, ...] predictions: The predictions.
    :param tuple[RunRecord, ...] best: The usable best-point runs.
    :returns: One line per response outside its interval or unmeasured.
    :rtype: tuple[str, ...]
    """
    lines = []
    for prediction in predictions:
        mean = response_mean(best, prediction.response)
        if mean is None:
            lines.append(f"{prediction.response} was not measured")
        elif not prediction.low <= mean <= prediction.high:
            lines.append(
                f"{prediction.response} measured {mean:g}, outside the "
                f"predicted {prediction.low:g} to {prediction.high:g}"
            )
    return tuple(lines)


def limit_failures(
    objective: Objective, best: tuple[RunRecord, ...]
) -> tuple[str, ...]:
    """
    Find the limits the measured means break.

    :param Objective objective: The objective and its limits.
    :param tuple[RunRecord, ...] best: The usable best-point runs.
    :returns: One line per broken limit; an unmeasured response is not
        reported again here.
    :rtype: tuple[str, ...]
    """
    lines = []
    for limit in objective.limits:
        mean = response_mean(best, limit.response)
        if mean is not None and not allowed(mean, limit):
            lines.append(
                f"{limit.response} measured {mean:g}, over the limit "
                f"{limit.comparator.value} {limit.bound:g}"
            )
    return tuple(lines)


def gain_failures(
    objective: Objective,
    best: tuple[RunRecord, ...],
    base: tuple[RunRecord, ...],
    noise_bar: float | None,
) -> tuple[str, ...]:
    """
    Check that the point beats the baseline by more than the noise bar.

    :param Objective objective: The objective.
    :param tuple[RunRecord, ...] best: The usable best-point runs.
    :param tuple[RunRecord, ...] base: The usable baseline runs.
    :param float | None noise_bar: The smallest gain that counts.
    :returns: One line when the gain is missing or too small.
    :rtype: tuple[str, ...]
    """
    mine = response_mean(best, objective.response)
    theirs = response_mean(base, objective.response)
    if mine is None or theirs is None:
        return (f"{objective.response} is missing for the baseline",)
    gain = sign(objective.goal) * (mine - theirs)
    if gain > (noise_bar or 0.0):
        return ()
    return (
        f"{objective.response} gain over the baseline is {gain:g}, "
        "not above the noise bar",
    )


def guard_failures(guard_loss: bool | None) -> tuple[str, ...]:
    """
    Check the quality guard result.

    :param bool | None guard_loss: True for a loss, None when not run.
    :returns: One line when the guard did not run or found a loss.
    :rtype: tuple[str, ...]
    """
    if guard_loss is None:
        return ("the quality guard did not run",)
    if guard_loss:
        return ("the quality guard found a loss",)
    return ()
