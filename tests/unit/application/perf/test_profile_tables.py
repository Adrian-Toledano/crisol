"""Tests for the top-functions tables of a profile.

The file is ordered functions, then tests.
"""

import pytest

from crisol.application.perf.profile import build_tables
from crisol.domain.perf import FunctionProfile


def fn(
    name: str, ncalls: int, tottime: float, line: int = 1
) -> FunctionProfile:
    """
    Build a function profile whose cumulative time equals its own time.

    :param str name: The function name.
    :param int ncalls: The number of calls.
    :param float tottime: Own time.
    :param int line: The line.
    :returns: The record.
    :rtype: FunctionProfile
    """
    return FunctionProfile("m", name, line, ncalls, tottime, tottime)


def test_own_time_table_is_sorted_by_own_time() -> None:
    """
    The own-time table lists the slowest function first.

    :returns: None. A pass means names come in descending own time.
    :rtype: None
    """
    tables = build_tables([fn("a", 1, 1.0), fn("b", 1, 3.0), fn("c", 1, 2.0)])
    assert [r.function.function for r in tables.by_own_time] == ["b", "c", "a"]


def test_calls_table_is_sorted_by_call_count() -> None:
    """
    The call table lists the most called function first.

    :returns: None. A pass means names come in descending call count.
    :rtype: None
    """
    tables = build_tables([fn("a", 5, 1.0), fn("b", 50, 0.1), fn("c", 9, 2)])
    assert [r.function.function for r in tables.by_calls] == ["b", "c", "a"]


def test_each_table_keeps_only_the_top_rows() -> None:
    """
    Only `top` rows are kept in each table.

    :returns: None. A pass means two rows per table when top is 2.
    :rtype: None
    """
    functions = [fn(f"f{i}", i + 1, float(i)) for i in range(5)]
    tables = build_tables(functions, top=2)
    assert len(tables.by_own_time) == 2
    assert len(tables.by_calls) == 2


def test_default_top_is_twenty() -> None:
    """
    The plan asks for the top 20.

    :returns: None. A pass means 20 rows out of 30 functions.
    :rtype: None
    """
    functions = [fn(f"f{i}", i + 1, float(i)) for i in range(30)]
    assert len(build_tables(functions).by_own_time) == 20


def test_share_is_of_the_total_own_time_and_total_calls() -> None:
    """
    Own-time rows show their share of all own time, call rows of all calls.

    :returns: None. A pass means 0.75 of the time and 0.8 of the calls.
    :rtype: None
    """
    tables = build_tables([fn("a", 8, 3.0), fn("b", 2, 1.0)])
    assert tables.by_own_time[0].share == pytest.approx(0.75)
    assert tables.by_calls[0].share == pytest.approx(0.8)


def test_total_seconds_is_the_sum_of_own_times() -> None:
    """
    The table carries the total own time the shares divide by.

    :returns: None. A pass means 4.0 seconds.
    :rtype: None
    """
    tables = build_tables([fn("a", 8, 3.0), fn("b", 2, 1.0)])
    assert tables.total_s == pytest.approx(4.0)


def test_ties_are_broken_by_label() -> None:
    """
    Equal rows come out in a stable order, by label.

    :returns: None. A pass means "a" before "b" on a tie.
    :rtype: None
    """
    tables = build_tables([fn("b", 1, 1.0), fn("a", 1, 1.0)])
    assert [r.function.function for r in tables.by_own_time] == ["a", "b"]
    assert [r.function.function for r in tables.by_calls] == ["a", "b"]


def test_empty_profile_gives_empty_tables_and_zero_shares() -> None:
    """
    No functions means no rows and no division by zero.

    :returns: None. A pass means empty tables and a zero total.
    :rtype: None
    """
    tables = build_tables([])
    assert tables.by_own_time == ()
    assert tables.by_calls == ()
    assert tables.total_s == 0.0


def test_zero_total_time_gives_zero_share() -> None:
    """
    Functions with no measured time have a share of zero.

    :returns: None. A pass means share 0.0.
    :rtype: None
    """
    tables = build_tables([fn("a", 3, 0.0)])
    assert tables.by_own_time[0].share == 0.0


def test_overhead_factor_is_carried_beside_the_tables() -> None:
    """
    The profiling overhead factor given by the caller is kept as is.

    :returns: None. A pass means 1.45 comes back, and None stays None.
    :rtype: None
    """
    assert build_tables([], overhead_factor=1.45).overhead_factor == 1.45
    assert build_tables([]).overhead_factor is None


def test_bad_top_or_overhead_is_refused() -> None:
    """
    A top below 1 or an overhead factor below 1 is refused.

    :returns: None. A pass means a ValueError names the argument.
    :rtype: None
    """
    with pytest.raises(ValueError, match="top"):
        build_tables([], top=0)
    with pytest.raises(ValueError, match="overhead"):
        build_tables([], overhead_factor=0.5)


def test_a_top_of_one_is_allowed() -> None:
    """
    The smallest top is 1 and keeps one row per table.

    :returns: None. A pass means one row in each table.
    :rtype: None
    """
    tables = build_tables([fn("a", 1, 1.0), fn("b", 2, 2.0)], top=1)
    assert len(tables.by_own_time) == 1
    assert len(tables.by_calls) == 1
