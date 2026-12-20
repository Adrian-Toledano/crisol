"""Pass rates and the paired comparison of two eval runs.

Pure functions over `EvalResult` lists, standard library only. The range
of the difference is a normal approximation and is only reported; whether
two runs can be told apart is decided by the exact two-sided sign test on
the items where exactly one run passed, because the approximation calls a
handful of one-way items a difference. The file is ordered constants,
classes, functions.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from crisol.domain.evals import EvalResult

Z_95 = 1.96
ALPHA = 0.05
EVEN_ODDS = 0.5


@dataclass(frozen=True, slots=True)
class Rate:
    """
    A pass rate with its 95 percent Wilson score interval.

    :ivar int passes: Items that passed.
    :ivar int n: Items scored.
    :ivar float rate: passes / n, or 0.0 when n is 0.
    :ivar float low: Lower end of the interval, 0 or greater.
    :ivar float high: Upper end of the interval, 1 or less; the whole range
        [0, 1] when n is 0.
    """

    passes: int
    n: int
    rate: float
    low: float
    high: float


@dataclass(frozen=True, slots=True)
class PairedComparison:
    """
    Two runs compared item by item on the ids both have.

    :ivar int n: Items present in both runs.
    :ivar int both_pass: Items both runs passed.
    :ivar int only_a: Items only A passed.
    :ivar int only_b: Items only B passed.
    :ivar int both_fail: Items neither run passed.
    :ivar float difference: (only_a - only_b) / n, A minus B as a fraction;
        0.0 when n is 0.
    :ivar float low: Lower end of the 95 percent range of the difference.
    :ivar float high: Upper end of the 95 percent range of the difference.
    :ivar float p_value: Exact two-sided sign test on the items where only
        one run passed; 1.0 when there are none.
    :ivar bool distinguishable: True only when `p_value` is below 0.05. The
        range of the difference then excludes 0 too (checked for up to 80
        one-way items on each side), so the two never disagree.
    :ivar tuple[str, ...] missing_in_a: Ids only B has, sorted.
    :ivar tuple[str, ...] missing_in_b: Ids only A has, sorted.
    """

    n: int
    both_pass: int
    only_a: int
    only_b: int
    both_fail: int
    difference: float
    low: float
    high: float
    p_value: float
    distinguishable: bool
    missing_in_a: tuple[str, ...]
    missing_in_b: tuple[str, ...]

    @property
    def passes_a(self) -> int:
        """
        Items A passed among the paired ones.

        :returns: both_pass + only_a.
        :rtype: int
        """
        return self.both_pass + self.only_a

    @property
    def passes_b(self) -> int:
        """
        Items B passed among the paired ones.

        :returns: both_pass + only_b.
        :rtype: int
        """
        return self.both_pass + self.only_b


def pass_rate(results: Sequence[EvalResult]) -> Rate:
    """
    Compute the pass rate and its 95 percent Wilson interval.

    :param Sequence[EvalResult] results: The scored items.
    :returns: The rate; for no results n is 0 and the range is [0, 1].
    :rtype: Rate
    """
    n = len(results)
    passes = sum(1 for result in results if result.passed)
    if n == 0:
        return Rate(passes=0, n=0, rate=0.0, low=0.0, high=1.0)
    rate = passes / n
    z2 = Z_95**2
    scale = 1 + z2 / n
    centre = (rate + z2 / (2 * n)) / scale
    spread = rate * (1 - rate) / n + z2 / (4 * n * n)
    half = Z_95 * math.sqrt(spread) / scale
    return Rate(
        passes=passes,
        n=n,
        rate=rate,
        low=max(0.0, centre - half),
        high=min(1.0, centre + half),
    )


def compare_paired(
    a: Sequence[EvalResult], b: Sequence[EvalResult]
) -> PairedComparison:
    """
    Compare two runs on the items they share.

    :param Sequence[EvalResult] a: The first run.
    :param Sequence[EvalResult] b: The second run.
    :returns: The counts, the difference A minus B and its 95 percent range.
    :rtype: PairedComparison
    :raises ValueError: If an item id appears twice on one side. The message
        names the id.
    """
    by_a = _index_by_id(a, "A")
    by_b = _index_by_id(b, "B")
    shared = sorted(by_a.keys() & by_b.keys())
    only_a = sum(1 for i in shared if by_a[i] and not by_b[i])
    only_b = sum(1 for i in shared if by_b[i] and not by_a[i])
    both_pass = sum(1 for i in shared if by_a[i] and by_b[i])
    n = len(shared)
    difference, low, high = _difference_range(only_a, only_b, n)
    p_value = sign_test_p(only_a, only_b)
    return PairedComparison(
        n=n,
        both_pass=both_pass,
        only_a=only_a,
        only_b=only_b,
        both_fail=n - both_pass - only_a - only_b,
        difference=difference,
        low=low,
        high=high,
        p_value=p_value,
        distinguishable=p_value < ALPHA,
        missing_in_a=tuple(sorted(by_b.keys() - by_a.keys())),
        missing_in_b=tuple(sorted(by_a.keys() - by_b.keys())),
    )


def _index_by_id(results: Sequence[EvalResult], side: str) -> dict[str, bool]:
    """
    Map each item id to whether it passed.

    :param Sequence[EvalResult] results: One run.
    :param str side: The side name, for the error message.
    :returns: The pass flag per item id.
    :rtype: dict[str, bool]
    :raises ValueError: If an id appears twice.
    """
    passed: dict[str, bool] = {}
    for result in results:
        if result.item_id in passed:
            raise ValueError(
                f"duplicate item id {result.item_id!r} in run {side}"
            )
        passed[result.item_id] = result.passed
    return passed


def _difference_range(
    only_a: int, only_b: int, n: int
) -> tuple[float, float, float]:
    """
    Compute the difference and its paired normal-approximation range.

    :param int only_a: Items only A passed.
    :param int only_b: Items only B passed.
    :param int n: Paired items.
    :returns: The difference, its low end and its high end.
    :rtype: tuple[float, float, float]
    """
    if n == 0 or only_a + only_b == 0:
        return 0.0, 0.0, 0.0
    net = only_a - only_b
    variance = max(0.0, (only_a + only_b) - net * net / n)
    half = Z_95 * math.sqrt(variance) / n
    difference = net / n
    return difference, difference - half, difference + half


def sign_test_p(only_a: int, only_b: int) -> float:
    """
    Compute the exact two-sided sign test on the discordant items.

    :param int only_a: Items only A passed.
    :param int only_b: Items only B passed.
    :returns: Twice the chance of a split at least this uneven under even
        odds, at most 1.0; 1.0 when there are no such items.
    :rtype: float
    """
    total = only_a + only_b
    smaller = min(only_a, only_b)
    tail = sum(math.comb(total, k) for k in range(smaller + 1))
    return min(1.0, 2 * tail * EVEN_ODDS**total)


def summary_line(comparison: PairedComparison) -> str:
    """
    Describe a comparison in one plain line.

    :param PairedComparison comparison: The comparison.
    :returns: A single line with the counts, the difference in points, the
        95 percent range and whether it can be told from noise.
    :rtype: str
    """
    if comparison.n == 0:
        return "no items in common; nothing to compare"
    verdict = (
        "distinguishable"
        if comparison.distinguishable
        else "not distinguishable from noise"
    )
    return (
        f"A {comparison.passes_a}/{comparison.n}, "
        f"B {comparison.passes_b}/{comparison.n}; "
        f"difference {_points(comparison.difference)} points "
        f"(95% range {_points(comparison.low)} to "
        f"{_points(comparison.high)}); "
        f"sign test p {comparison.p_value:.3f}; {verdict}"
    )


def _points(fraction: float) -> str:
    """
    Format a fraction as signed percentage points.

    :param float fraction: The fraction, such as 0.06.
    :returns: The signed value with one decimal, such as `+6.0`.
    :rtype: str
    """
    return f"{fraction * 100:+.1f}"
