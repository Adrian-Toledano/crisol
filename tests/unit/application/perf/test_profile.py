"""Tests for running a command under cProfile and reading the stats.

The profiled work is a small deterministic function; no test asserts on
real time, only on call counts and on shape.

The file is ordered functions, then tests.
"""

import cProfile
from collections.abc import Sequence
from pathlib import Path

import pytest

from crisol.application.perf.profile import (
    module_of,
    profile_call,
    profile_command,
    read_dump,
    read_profile,
    to_function,
)

CALLS = 5


def leaf() -> int:
    """
    Do a little work.

    :returns: A number.
    :rtype: int
    """
    return sum(range(10))


def work() -> None:
    """
    Call `leaf` a known number of times.

    :returns: Nothing.
    :rtype: None
    """
    for _ in range(CALLS):
        leaf()


def entry(argv: Sequence[str]) -> None:
    """
    Stand in for the command line entry: run, then exit like Typer.

    :param Sequence[str] argv: The arguments, used to pick the work.
    :returns: Never.
    :rtype: None
    :raises SystemExit: Always, with code 0.
    """
    if "--work" in argv:
        work()
    raise SystemExit(0)


def test_profile_call_counts_each_call() -> None:
    """
    The leaf function is listed with the number of times it was called.

    :returns: None. A pass means `leaf` has `CALLS` calls.
    :rtype: None
    """
    functions = profile_call(work)
    leaves = [f for f in functions if f.function == "leaf"]
    assert [f.ncalls for f in leaves] == [CALLS]


def test_profile_call_names_the_module() -> None:
    """
    A function of this test module is named by its file.

    :returns: None. A pass means the module label ends with the test file.
    :rtype: None
    """
    functions = profile_call(work)
    leaf_profile = next(f for f in functions if f.function == "leaf")
    assert leaf_profile.module.endswith("test_profile.py")
    assert leaf_profile.line > 0


def test_profile_call_keeps_cumulative_at_least_own_time() -> None:
    """
    Every row satisfies the record rule `cumtime >= tottime`.

    :returns: None. A pass means no row broke the rule (the record would
        have refused it).
    :rtype: None
    """
    functions = profile_call(work)
    assert all(f.cumtime >= f.tottime for f in functions)


def test_profile_call_includes_builtins_with_line_zero() -> None:
    """
    Built-in calls have no line and are kept with line zero.

    :returns: None. A pass means a built-in row (`sum`) has line 0.
    :rtype: None
    """
    functions = profile_call(work)
    built_in = [f for f in functions if "sum" in f.function]
    assert built_in
    assert all(f.line == 0 for f in built_in)


def test_profile_command_runs_the_entry_and_swallows_exit() -> None:
    """
    The entry runs with the arguments and its exit is not an error.

    :returns: None. A pass means `work` ran (leaf is listed) and no
        SystemExit escaped.
    :rtype: None
    """
    functions = profile_command(entry, ("--work",))
    assert any(f.function == "leaf" for f in functions)


def test_profile_command_does_not_run_work_without_the_flag() -> None:
    """
    The arguments reach the entry.

    :returns: None. A pass means `leaf` is absent without the flag.
    :rtype: None
    """
    functions = profile_command(entry, ())
    assert not any(f.function == "leaf" for f in functions)


def test_read_dump_matches_the_profiler(tmp_path: Path) -> None:
    """
    A dump file written by `python -m cProfile -o` reads like the live
    profiler.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the same call count for `leaf`.
    :rtype: None
    """
    profiler = cProfile.Profile()
    profiler.runcall(work)
    dump = tmp_path / "out.prof"
    profiler.dump_stats(str(dump))
    from_dump = [f for f in read_dump(dump) if f.function == "leaf"]
    live = [f for f in read_profile(profiler) if f.function == "leaf"]
    assert [f.ncalls for f in from_dump] == [f.ncalls for f in live]


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("~", "built-in"),
        ("/w/crisol/src/crisol/app.py", "crisol/app.py"),
        ("/v/lib/site-packages/httpx/_api.py", "httpx/_api.py"),
        ("/usr/lib/python3.12/os.py", "/usr/lib/python3.12/os.py"),
        ("/w/src/crisol/src/app.py", "app.py"),
        ("/w/src/", "/w/src/"),
        ("/v/site-packages/", "/v/site-packages/"),
        ("/v/site-packages/x/src/", "x/src/"),
        ("/v/site-packages/x/src/y.py", "y.py"),
        ("/w/src/a/site-packages/b.py", "a/site-packages/b.py"),
    ],
)
def test_module_of_shortens_known_roots(filename: str, expected: str) -> None:
    """
    Source and site-packages paths are shortened, others kept.

    :param str filename: The path pstats reports.
    :param str expected: The module label.
    :returns: None. A pass means the label equals the expected one.
    :rtype: None
    """
    assert module_of(filename) == expected


def test_to_function_never_lets_cumulative_time_fall_below_own_time() -> None:
    """
    A recursive function can report less cumulative than own time.

    :returns: None. A pass means 0.4 cumulative with 0.5 own becomes 0.5,
        and a normal pair is kept.
    :rtype: None
    """
    key = ("/w/src/pkg/mod.py", 7, "f")
    assert to_function(key, 3, 0.5, 0.4).cumtime == 0.5
    assert to_function(key, 3, 0.5, 0.9).cumtime == 0.9


def test_a_caller_keeps_its_own_time_apart_from_its_cumulative_time() -> None:
    """
    The own time of a caller leaves out the time of what it calls.

    :returns: None. A pass means `work` has a cumulative time above its
        own time (the calls to `leaf` are in the first only).
    :rtype: None
    """
    functions = profile_call(work)
    caller = next(f for f in functions if f.function == "work")
    assert caller.cumtime > caller.tottime
