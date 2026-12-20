"""Pure error, t critical values from a table, and the curvature test.

Pure error is the spread of runs that share a coded point (replicated
corners and center points). It does not depend on the model, so it judges
the model's terms. No statistics library is used: the two-sided 95 percent
t values are a table.

Replicates are also blocks, so a shift between blocks counts as noise
here. That makes the bar a little high, never too low.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from math import sqrt
from statistics import fmean

from crisol.domain.tuning_runs import CurvatureTest, RunKind, RunRecord

SMALL_DF = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)  # fmt: skip
LARGE_DF = ((1000, 1.962), (120, 1.980), (60, 2.000), (40, 2.021))
POOLED_KINDS = (RunKind.CORNER, RunKind.CENTER)


@dataclass(frozen=True, slots=True)
class PureError:
    """
    The noise estimate from repeated runs.

    :ivar float | None sd: The pooled standard deviation, or None when no
        point was run twice.
    :ivar int df: Its degrees of freedom, zero or more.
    """

    sd: float | None
    df: int


def t_critical(df: int) -> float:
    """
    Look up the two-sided 95 percent critical value of the t distribution.

    Above 30 degrees the value of the next lower row of the table is used
    (40, 60, 120, 1000), which is slightly high, never low.

    :param int df: The degrees of freedom, 1 or more.
    :returns: The critical value.
    :rtype: float
    :raises ValueError: If `df` is below 1.
    """
    if df < 1:
        raise ValueError("degrees of freedom must be at least 1")
    if df <= len(SMALL_DF):
        return SMALL_DF[df - 1]
    for floor, value in LARGE_DF:
        if df >= floor:
            return value
    return SMALL_DF[-1]


def pure_error(records: list[RunRecord], response: str) -> PureError:
    """
    Pool the spread of runs that share a coded point.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: The pooled sd and its degrees of freedom.
    :rtype: PureError
    """
    total = 0.0
    df = 0
    for values in grouped_values(records, response).values():
        mean = fmean(values)
        total += sum((v - mean) ** 2 for v in values)
        df += len(values) - 1
    if df == 0:
        return PureError(sd=None, df=0)
    return PureError(sd=sqrt(total / df), df=df)


def grouped_values(
    records: list[RunRecord], response: str
) -> dict[tuple[float, ...], list[float]]:
    """
    Group the usable corner and center values by coded point.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: A mapping from coded point to its values.
    :rtype: dict[tuple[float, ...], list[float]]
    """
    groups: dict[tuple[float, ...], list[float]] = {}
    for record in records:
        value = record.value(response)
        pooled = record.planned.kind in POOLED_KINDS
        if record.usable and pooled and value is not None:
            groups.setdefault(record.planned.coded, []).append(value)
    return groups


def curvature_test(
    records: list[RunRecord],
    response: str,
    noise: PureError,
    approximate: bool,
) -> CurvatureTest | None:
    """
    Compare the mean of the center runs with the mean of the corners.

    A large difference means the response bends between the levels, so a
    straight line is not enough.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :param PureError noise: The pure error of the same runs.
    :param bool approximate: True when a categorical factor makes the
        centers differ; passed to the result.
    :returns: The test, or None when there are no center or no corner
        runs.
    :rtype: CurvatureTest | None
    """
    center = kind_values(records, response, RunKind.CENTER)
    corner = kind_values(records, response, RunKind.CORNER)
    if not center or not corner:
        return None
    difference = fmean(center) - fmean(corner)
    ratio = curvature_ratio(difference, noise, len(center), len(corner))
    return CurvatureTest(
        response=response,
        center_mean=fmean(center),
        corner_mean=fmean(corner),
        difference=difference,
        t_ratio=ratio,
        significant=is_significant(difference, ratio, noise),
        approximate=approximate,
    )


def kind_values(
    records: list[RunRecord], response: str, kind: RunKind
) -> list[float]:
    """
    List the usable values of one kind of run.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :param RunKind kind: The kind to keep.
    :returns: The values.
    :rtype: list[float]
    """
    values = []
    for record in records:
        value = record.value(response)
        if record.usable and record.planned.kind is kind and value is not None:
            values.append(value)
    return values


def curvature_ratio(
    difference: float, noise: PureError, centers: int, corners: int
) -> float | None:
    """
    Divide the difference by its standard error.

    :param float difference: Center mean minus corner mean.
    :param PureError noise: The pure error.
    :param int centers: How many center runs.
    :param int corners: How many corner runs.
    :returns: The t ratio, or None without noise or when the noise is 0.
    :rtype: float | None
    """
    if noise.sd is None or noise.sd == 0.0:
        return None
    error = noise.sd * sqrt(1 / centers + 1 / corners)
    return difference / error


def is_significant(
    difference: float, ratio: float | None, noise: PureError
) -> bool:
    """
    Decide whether the curvature difference stands out from the noise.

    :param float difference: Center mean minus corner mean.
    :param float | None ratio: The t ratio, or None.
    :param PureError noise: The pure error.
    :returns: True when |t| reaches the table value; when the noise is
        exactly zero, True for any difference; False without noise data.
    :rtype: bool
    """
    if ratio is not None:
        return abs(ratio) >= t_critical(noise.df)
    return noise.sd == 0.0 and difference != 0.0
