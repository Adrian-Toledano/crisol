"""Pick the rows of one commit by a whole sha or its leading part.

`compare`, `report`, `perf_store` and `profile_csv` share this one rule:
a prefix that fits more than one commit is an error, so rows of different
commits are never mixed.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from crisol.application.perf.perf_parts import PerfError

SHORT_LENGTH = 7


class CommitRow(Protocol):
    """
    A perf row that says which commit it measured.

    :ivar str git_sha: The commit, empty when unknown.
    :ivar datetime | None timestamp: When the row was taken, if known.
    """

    @property
    def git_sha(self) -> str:
        """
        Give the commit.

        :returns: The sha.
        :rtype: str
        """
        ...

    @property
    def timestamp(self) -> datetime | None:
        """
        Give the time.

        :returns: When the row was taken, or None.
        :rtype: datetime | None
        """
        ...


def rows_of_commit[Row: CommitRow](rows: Sequence[Row], sha: str) -> list[Row]:
    """
    Keep the rows of the one commit that `sha` names.

    :param Sequence[Row] rows: Rows of any commits.
    :param str sha: The whole sha or its leading part.
    :returns: The rows whose `git_sha` starts with `sha`; none for an
        empty `sha`.
    :rtype: list[Row]
    :raises PerfError: If `sha` fits more than one distinct commit; the
        message lists each candidate and the time of its latest row.
    """
    if not sha:
        return []
    chosen = [row for row in rows if row.git_sha.startswith(sha)]
    if len({row.git_sha for row in chosen}) > 1:
        raise PerfError(ambiguity_message(sha, chosen))
    return chosen


def ambiguity_message(sha: str, rows: Sequence[CommitRow]) -> str:
    """
    Say which commits a prefix fits.

    :param str sha: The prefix.
    :param Sequence[CommitRow] rows: The rows that match it.
    :returns: One line per candidate, then a hint.
    :rtype: str
    """
    latest: dict[str, datetime | None] = {}
    for row in rows:
        latest[row.git_sha] = newer(latest.get(row.git_sha), row.timestamp)
    lines = [f"The sha '{sha}' fits {len(latest)} commits:"]
    for full, stamp in sorted(latest.items()):
        when = "no time" if stamp is None else stamp.isoformat()
        lines.append(f"  {full[:SHORT_LENGTH]}  latest row {when}")
    lines.append("Give more characters of the sha.")
    return "\n".join(lines)


def newer(first: datetime | None, second: datetime | None) -> datetime | None:
    """
    Pick the later of two optional times.

    :param datetime | None first: One time.
    :param datetime | None second: Another time.
    :returns: The later one, or the one that is not None.
    :rtype: datetime | None
    """
    if first is None or second is None:
        return first or second
    return max(first, second)
