"""Repeatability statistics and the smallest effect a design can see.

The noise run repeats the baseline; the spread of those runs says how much
a response moves when nothing changes. From it, and the number of runs in
the design, comes the smallest effect the design could tell from noise:
the table t value times the error of an effect, `2 * sd / sqrt(runs)`.

The file is ordered constants, then functions.
"""

from math import sqrt
from statistics import fmean, stdev

from crisol.application.tuning.error import t_critical
from crisol.domain.tuning_runs import Repeatability, RunKind, RunRecord

MIN_RUNS = 2


def repeatability(
    records: list[RunRecord], response: str, design_runs: int
) -> Repeatability:
    """
    Summarize the baseline runs of one response.

    :param list[RunRecord] records: The measured runs; only usable
        baseline runs with the response are used.
    :param str response: The response name.
    :param int design_runs: How many usable runs the design will have, 1
        or more.
    :returns: The mean, spread, CV and smallest visible effect.
    :rtype: Repeatability
    :raises ValueError: If `design_runs` is below 1 or fewer than two
        baseline runs measured the response.
    """
    if design_runs < 1:
        raise ValueError("design_runs must be at least 1")
    values = baseline_values(records, response)
    if len(values) < MIN_RUNS:
        raise ValueError(f"need two baseline runs of {response}")
    mean = fmean(values)
    sd = stdev(values)
    return Repeatability(
        response=response,
        runs=len(values),
        mean=mean,
        sd=sd,
        cv_pct=cv_percent(sd, mean),
        smallest_visible_effect=visible_effect(sd, len(values), design_runs),
    )


def baseline_values(records: list[RunRecord], response: str) -> list[float]:
    """
    List the values of the usable baseline runs.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: The values.
    :rtype: list[float]
    """
    values = []
    for record in records:
        value = record.value(response)
        is_baseline = record.planned.kind is RunKind.BASELINE
        if record.usable and is_baseline and value is not None:
            values.append(value)
    return values


def cv_percent(sd: float, mean: float) -> float:
    """
    Express the spread as a percent of the mean.

    :param float sd: The standard deviation.
    :param float mean: The mean.
    :returns: `sd / |mean| * 100`, or 0 when the mean is 0.
    :rtype: float
    """
    if mean == 0.0:
        return 0.0
    return sd / abs(mean) * 100.0


def visible_effect(sd: float, baseline_runs: int, design_runs: int) -> float:
    """
    Find the smallest effect a design of `design_runs` runs can see.

    :param float sd: The baseline standard deviation.
    :param int baseline_runs: How many baseline runs gave it.
    :param int design_runs: The runs of the design.
    :returns: Table t for `baseline_runs - 1` degrees times
        `2 * sd / sqrt(design_runs)`.
    :rtype: float
    """
    return t_critical(baseline_runs - 1) * 2 * sd / sqrt(design_runs)
