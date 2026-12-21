"""Compare the measurements of two commits.

Pure functions over `PerfRow` tuples. A probe shows its median and range
in each commit and the ratio of the medians. A change is marked ONLY when
the two ranges (min to max) do not overlap; a bigger median inside an
overlapping range is noise as far as these runs can tell. A probe whose
row is not ok, has one run or has a zero-width range (min equals max)
has no range to overlap, so it is "not comparable", never a change. The
text gives numbers and never judges them.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from crisol.application.perf.commit_rows import rows_of_commit
from crisol.application.perf.perf_csv import PerfRow
from crisol.application.perf.report import latest_rows
from crisol.domain.perf import PROBE_GROUPS, PerfSummary, ProbeStatus

ABOVE = "B above A"
BELOW = "B below A"
OVERLAP = "ranges overlap"
NOT_COMPARABLE = "not comparable"
ONLY_A = "only in A"
ONLY_B = "only in B"


@dataclass(frozen=True, slots=True)
class Comparison:
    """
    One probe measured in two commits.

    :ivar str group: The probe group.
    :ivar str probe: The probe name.
    :ivar PerfSummary | None a: The summary in commit A, None if absent.
    :ivar PerfSummary | None b: The summary in commit B, None if absent.
    :ivar str verdict: `ABOVE`, `BELOW`, `OVERLAP`, `NOT_COMPARABLE`,
        `ONLY_A` or `ONLY_B`.
    """

    group: str
    probe: str
    a: PerfSummary | None
    b: PerfSummary | None
    verdict: str


def compare_commits(
    rows: Sequence[PerfRow],
    sha_a: str,
    sha_b: str,
) -> tuple[Comparison, ...]:
    """
    Compare every probe measured in commit A or commit B.

    :param Sequence[PerfRow] rows: Rows of any commits.
    :param str sha_a: Commit A, the whole sha or its leading part.
    :param str sha_b: Commit B, the whole sha or its leading part.
    :returns: One comparison per probe, groups in `PROBE_GROUPS` order,
        then by probe name.
    :rtype: tuple[Comparison, ...]
    """
    side_a = latest_rows(rows_of(rows, sha_a))
    side_b = latest_rows(rows_of(rows, sha_b))
    keys = sorted(
        side_a.keys() | side_b.keys(),
        key=lambda key: (PROBE_GROUPS.index(key[0]), key[1]),
    )
    return tuple(
        build_comparison(key, side_a.get(key), side_b.get(key)) for key in keys
    )


def rows_of(rows: Sequence[PerfRow], sha: str) -> list[PerfRow]:
    """
    Keep the rows of one commit.

    :param Sequence[PerfRow] rows: The rows.
    :param str sha: The whole sha or its leading part, not empty.
    :returns: The rows whose `git_sha` starts with `sha`.
    :rtype: list[PerfRow]
    """
    if not sha:
        return []
    return rows_of_commit(rows, sha)


def build_comparison(
    key: tuple[str, str],
    row_a: PerfRow | None,
    row_b: PerfRow | None,
) -> Comparison:
    """
    Build the comparison of one probe.

    :param tuple[str, str] key: The group and the probe name.
    :param PerfRow | None row_a: The row in commit A.
    :param PerfRow | None row_b: The row in commit B.
    :returns: The comparison with its verdict.
    :rtype: Comparison
    """
    a = None if row_a is None else row_a.summary
    b = None if row_b is None else row_b.summary
    return Comparison(key[0], key[1], a, b, verdict_of(a, b))


def verdict_of(a: PerfSummary | None, b: PerfSummary | None) -> str:
    """
    Decide the marker: a change only when the ranges do not overlap.

    :param PerfSummary | None a: The summary in commit A.
    :param PerfSummary | None b: The summary in commit B.
    :returns: One of the verdict constants; `NOT_COMPARABLE` when a side
        is not ok, has one run or has no width.
    :rtype: str
    """
    if a is None:
        return ONLY_B
    if b is None:
        return ONLY_A
    if not (has_range(a) and has_range(b)):
        return NOT_COMPARABLE
    if ranges_overlap(a.min_s, a.max_s, b.min_s, b.max_s):
        return OVERLAP
    return ABOVE if b.min_s > a.max_s else BELOW


def has_range(summary: PerfSummary) -> bool:
    """
    Say whether a summary has a range worth comparing.

    :param PerfSummary summary: The summary.
    :returns: True when the row is ok, stands for at least two runs and
        its minimum is below its maximum.
    :rtype: bool
    """
    return (
        summary.status == ProbeStatus.OK
        and summary.n > 1
        and summary.min_s < summary.max_s
    )


def ranges_overlap(
    low_a: float,
    high_a: float,
    low_b: float,
    high_b: float,
) -> bool:
    """
    Say whether two closed ranges share at least one value.

    :param float low_a: The start of the first range.
    :param float high_a: The end of the first range.
    :param float low_b: The start of the second range.
    :param float high_b: The end of the second range.
    :returns: True when they overlap or touch.
    :rtype: bool
    """
    return low_a <= high_b and low_b <= high_a
