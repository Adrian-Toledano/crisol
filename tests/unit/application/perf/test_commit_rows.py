"""Tests for picking the rows of one commit by a sha prefix.

The file is ordered constants, functions, then tests.
"""

from datetime import datetime

import pytest

from crisol.application.perf.commit_rows import rows_of_commit
from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.profile_csv import ProfileCsvRow
from crisol.domain.perf import FunctionProfile

FULL_A = "abc1230000000000000000000000000000000000"
FULL_B = "abc9990000000000000000000000000000000000"
EARLY = datetime(2026, 1, 1, 10, 0)
LATE = datetime(2026, 1, 2, 10, 0)


def row(sha: str, stamp: datetime | None = EARLY) -> ProfileCsvRow:
    """
    Build a profile row of a commit.

    :param str sha: The commit.
    :param datetime | None stamp: When it was taken.
    :returns: The row.
    :rtype: ProfileCsvRow
    """
    function = FunctionProfile("m", "f", 1, 1, 1.0, 1.0)
    return ProfileCsvRow(function, "c", stamp, sha)


def test_a_unique_prefix_keeps_only_that_commit() -> None:
    """
    Check a prefix of one commit.

    :returns: None; a pass means the rows of the other commit are left out.
    :rtype: None
    """
    rows = [row(FULL_A), row(FULL_B)]
    assert rows_of_commit(rows, "abc12") == [rows[0]]


def test_the_same_commit_in_many_rows_is_not_ambiguous() -> None:
    """
    Check repeated rows of one full sha.

    :returns: None; a pass means both rows come back.
    :rtype: None
    """
    rows = [row(FULL_A), row(FULL_A, LATE)]
    assert rows_of_commit(rows, "abc") == rows


def test_a_prefix_of_two_commits_names_both_and_stops() -> None:
    """
    Check the ambiguity error.

    :returns: None; a pass means the error lists each short sha with the
        latest timestamp of its rows.
    :rtype: None
    """
    rows = [row(FULL_A, EARLY), row(FULL_A, LATE), row(FULL_B, EARLY)]
    with pytest.raises(PerfError) as caught:
        rows_of_commit(rows, "abc")
    text = str(caught.value)
    assert "abc1230" in text
    assert "abc9990" in text
    assert LATE.isoformat() in text
    assert "abc1230000" not in text


def test_an_empty_prefix_matches_nothing() -> None:
    """
    Check the empty prefix.

    :returns: None; a pass means no row is kept.
    :rtype: None
    """
    assert rows_of_commit([row(FULL_A)], "") == []


def test_a_row_with_no_timestamp_is_still_listed() -> None:
    """
    Check an ambiguous candidate whose rows have no time.

    :returns: None; a pass means the error is raised, not a crash.
    :rtype: None
    """
    with pytest.raises(PerfError):
        rows_of_commit([row(FULL_A, None), row(FULL_B, None)], "abc")
