"""Pass rates and the paired comparison of two eval runs.

Pure functions over `EvalResult` lists, standard library only. The range
of the difference is a normal approximation and is only reported; whether
two runs can be told apart is decided by the exact two-sided sign test on
the items where exactly one run passed, because the approximation calls a
handful of one-way items a difference. The file is ordered constants,
classes, functions.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from crisol.domain.evals import EvalResult
from crisol.domain.models import PRESET_SEPARATOR

Z_95 = 1.96
ALPHA = 0.05
EVEN_ODDS = 0.5
# The run mode of a suite that `--against` ended early (ADR-0040).
STOPPED_MODE = "quick-stopped"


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


class ReferenceBuildError(ValueError):
    """
    The reference was run on another server build, or a build is unknown.
    """


class EarlyVerdict(StrEnum):
    """
    What a count bound against a reference score has decided.

    :cvar WORSE: The candidate cannot reach the reference any more.
    :cvar MATCHES: The candidate already has the reference score.
    """

    WORSE = "worse"
    MATCHES = "matches"


class EarlyStop:
    """
    Tracks, suite by suite, whether a run against a reference is decided.

    The rule is exact on the fixed sample and is not a test of the whole
    suite (ADR-0040): it only counts passes against the reference score.
    """

    def __init__(
        self, reference: Mapping[str, int], totals: Mapping[str, int]
    ) -> None:
        """
        Build the tracker.

        :param Mapping[str, int] reference: The reference passes by suite;
            a suite not named never stops.
        :param Mapping[str, int] totals: Items of each suite in the run.
        :returns: Nothing.
        :rtype: None
        """
        self._reference = dict(reference)
        self._totals = dict(totals)
        self._passes: Counter[str] = Counter()
        self._decided: set[str] = set()

    def decided(self, suite: str) -> bool:
        """
        Tell whether the suite needs no more items.

        :param str suite: The suite name.
        :returns: True once a verdict was reached for it.
        :rtype: bool
        """
        return suite in self._decided

    def note(self, suite: str, passed: bool, position: int) -> str:
        """
        Record one scored item and say whether it decided the suite.

        :param str suite: The suite name.
        :param bool passed: Whether the item passed.
        :param int position: Items of the suite scored so far, this one
            included.
        :returns: The decision text, or empty while it is open.
        :rtype: str
        """
        if suite not in self._reference:
            return ""
        self._passes[suite] += int(passed)
        total = self._totals[suite]
        verdict = early_verdict(
            self._passes[suite], total - position, self._reference[suite]
        )
        if verdict is None:
            return ""
        self._decided.add(suite)
        return decision_text(verdict, position, total)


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


def early_verdict(
    passes: int, remaining: int, reference: int
) -> EarlyVerdict | None:
    """
    Apply the count bound: can the candidate still end below the reference?

    :param int passes: Passes of the candidate so far.
    :param int remaining: Items of the sample not yet scored.
    :param int reference: Passes of the reference on the same items.
    :returns: MATCHES when `passes >= reference`; WORSE when even passing
        every remaining item stays below it; None while it is open.
    :rtype: EarlyVerdict | None
    """
    if passes >= reference:
        return EarlyVerdict.MATCHES
    if passes + remaining < reference:
        return EarlyVerdict.WORSE
    return None


def decision_text(verdict: EarlyVerdict, position: int, total: int) -> str:
    """
    Say what was decided and where, about the sample only.

    :param EarlyVerdict verdict: The verdict.
    :param int position: The item that decided it, counted from 1.
    :param int total: Items of the sample.
    :returns: The sentence to print; it says "stopped early at n=12 of
        97" unless the last item decided.
    :rtype: str
    """
    words = (
        "worse than the reference"
        if verdict is EarlyVerdict.WORSE
        else "at least as good on this sample"
    )
    if position >= total:
        return f"{words}; decided at the last item"
    return f"{words}; stopped early at n={position} of {total}"


def reference_scores(
    rows: Sequence[EvalResult],
    model_id: str,
    think: bool | None,
    wanted: Mapping[tuple[str, str], str],
    mode: str,
) -> dict[str, int]:
    """
    Count the passes of the reference model on the items of each suite.

    Only rows of that model and preset with the same thinking switch, the
    same run mode and the item hash of the run count, so the reference
    answered the same prompts, tools, scoring inputs and answer budget. A
    row of a run stopped early (`quick-stopped`) never counts, and neither
    does one without a hash (an older file). When an item has several rows
    the last one wins.

    :param Sequence[EvalResult] rows: Stored results, in file order.
    :param str model_id: The reference, `model` or `model:preset`.
    :param bool | None think: The thinking switch of the run.
    :param Mapping[tuple[str, str], str] wanted: The item hash the run
        computes, by (suite, item id); its keys are the items of the run.
    :param str mode: The mode of the run, `quick` or `full`.
    :returns: The passes by suite name.
    :rtype: dict[str, int]
    :raises ValueError: If the reference has no matching row for some item
        of a suite; the message says what is needed.
    """
    last = _last_rows(rows, model_id, think, wanted, mode)
    scores: dict[str, int] = {}
    totals = Counter(suite for suite, _ in wanted)
    for suite, total in totals.items():
        found = [row.passed for key, row in last.items() if key[0] == suite]
        scores[suite] = _checked_score(model_id, suite, found, total, mode)
    return scores


def reference_builds(
    rows: Sequence[EvalResult],
    model_id: str,
    think: bool | None,
    wanted: Mapping[tuple[str, str], str],
    mode: str,
) -> frozenset[str]:
    """
    Collect the server builds of the rows that count as the reference.

    The rows are those `reference_scores` counts, one per item (the last).

    :param Sequence[EvalResult] rows: Stored results, in file order.
    :param str model_id: The reference, `model` or `model:preset`.
    :param bool | None think: The thinking switch of the run.
    :param Mapping[tuple[str, str], str] wanted: The item hash the run
        computes, by (suite, item id).
    :param str mode: The mode of the run, `quick` or `full`.
    :returns: The builds; an empty string stands for an unknown one.
    :rtype: frozenset[str]
    """
    last = _last_rows(rows, model_id, think, wanted, mode)
    return frozenset(row.server_build for row in last.values())


def check_reference_build(reference: frozenset[str], current: str) -> None:
    """
    Require the reference to have run on the build serving this run.

    An unknown build on either side is refused, as reuse never copies a
    result of an unknown build (ADR-0040).

    :param frozenset[str] reference: Builds of the reference rows.
    :param str current: The build the server reports now, or empty.
    :returns: Nothing.
    :rtype: None
    :raises ReferenceBuildError: If the builds differ or one is unknown;
        the message names both and says to run the reference again.
    """
    if not current:
        raise ReferenceBuildError(
            "--against cannot tell this server's build (unknown build); "
            "the score is not compared across builds that are not known"
        )
    if "" in reference:
        raise ReferenceBuildError(
            "the reference rows have an unknown build; run the reference "
            f"again on this server (build {current})"
        )
    if reference != {current}:
        ran = ", ".join(sorted(reference))
        raise ReferenceBuildError(
            f"the reference ran on build {ran}, this server is build "
            f"{current}; run the reference again on this server"
        )


def _last_rows(
    rows: Sequence[EvalResult],
    model_id: str,
    think: bool | None,
    wanted: Mapping[tuple[str, str], str],
    mode: str,
) -> dict[tuple[str, str], EvalResult]:
    """
    Pick the last matching row of each item of the run.

    :param Sequence[EvalResult] rows: Stored results, in file order.
    :param str model_id: The reference, `model` or `model:preset`.
    :param bool | None think: The thinking switch of the run.
    :param Mapping[tuple[str, str], str] wanted: The item hash by (suite,
        item id).
    :param str mode: The mode of the run.
    :returns: The row by (suite, item id).
    :rtype: dict[tuple[str, str], EvalResult]
    """
    base, _, preset = model_id.partition(PRESET_SEPARATOR)
    last: dict[tuple[str, str], EvalResult] = {}
    for row in rows:
        same = (row.model, row.preset, row.think) == (base, preset, think)
        key = (row.suite, row.item_id)
        if same and row.mode == mode and wanted.get(key) == row.item_hash:
            last[key] = row
    return last


def _checked_score(
    model_id: str, suite: str, found: Sequence[bool], total: int, mode: str
) -> int:
    """
    Count the passes, refusing a reference that misses items.

    :param str model_id: The reference, for the message.
    :param str suite: The suite name.
    :param Sequence[bool] found: Verdicts of the items that have a row.
    :param int total: Items of the suite in the run.
    :param str mode: `quick` or `full`, to name it in the advice.
    :returns: The passes.
    :rtype: int
    :raises ValueError: If some item has no matching row.
    """
    how = "with --quick" if mode == "quick" else "in full"
    if not found:
        raise ValueError(
            f"--against needs a reference run of {model_id} with the same "
            f"items and budget for {suite}; run it first {how}"
        )
    if len(found) < total:
        raise ValueError(
            f"{model_id} has stored rows for only {len(found)} of {total} "
            f"{suite} items that match this run's items and budget; run "
            f"it again {how}"
        )
    return sum(found)
