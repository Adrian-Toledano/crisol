"""Run a command in process under cProfile and read its function stats.

The profiled work is injected, so a test profiles a small function and
the CLI profiles the real entry point. The stats come from `pstats`, from
a live `cProfile.Profile` or from a dump file (`python -m cProfile -o`).

A profiler slows the run, so the numbers rank functions and are never
read as real seconds (plan, Per-function profile).

The file is ordered constants, then functions.
"""

import cProfile
import pstats
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from crisol.domain.perf import FunctionProfile

BUILT_IN_FILE = "~"
BUILT_IN_MODULE = "built-in"
SOURCE_MARKERS = ("/src/", "/site-packages/")
TOP = 20


@dataclass(frozen=True, slots=True)
class ProfileRow:
    """
    One line of a top table.

    :ivar FunctionProfile function: The function.
    :ivar float share: Its part of the total, 0 to 1: of all own time in
        the own-time table, of all calls in the call table.
    """

    function: FunctionProfile
    share: float


@dataclass(frozen=True, slots=True)
class ProfileTables:
    """
    The two tables of a profile and what they were divided by.

    :ivar tuple[ProfileRow, ...] by_own_time: The functions with the most
        own time, largest first.
    :ivar tuple[ProfileRow, ...] by_calls: The most called functions,
        largest first.
    :ivar float total_s: All own time, in profiler seconds (not real
        seconds).
    :ivar float | None overhead_factor: How many times the profiler
        slows the command (measured by spike P4), or None when unknown.
    """

    by_own_time: tuple[ProfileRow, ...]
    by_calls: tuple[ProfileRow, ...]
    total_s: float
    overhead_factor: float | None = None


def profile_call(run: Callable[[], object]) -> tuple[FunctionProfile, ...]:
    """
    Run the work under a fresh profiler and read its stats.

    :param Callable[[], object] run: The work; its result is dropped.
    :returns: One record per function seen, in no particular order.
    :rtype: tuple[FunctionProfile, ...]
    """
    profiler = cProfile.Profile()
    profiler.runcall(run)
    return read_profile(profiler)


def profile_command(
    entry: Callable[[Sequence[str]], object], argv: Sequence[str]
) -> tuple[FunctionProfile, ...]:
    """
    Run a command line entry point in process under the profiler.

    A `SystemExit` from the entry (Typer exits when a command ends) is
    the end of the command, not an error.

    :param Callable[[Sequence[str]], object] entry: Takes the arguments.
    :param Sequence[str] argv: The arguments of the command.
    :returns: One record per function seen.
    :rtype: tuple[FunctionProfile, ...]
    """
    return profile_call(lambda: call_entry(entry, argv))


def call_entry(
    entry: Callable[[Sequence[str]], object], argv: Sequence[str]
) -> None:
    """
    Call the entry and treat its exit as the end of the command.

    :param Callable[[Sequence[str]], object] entry: Takes the arguments.
    :param Sequence[str] argv: The arguments of the command.
    :returns: Nothing.
    :rtype: None
    """
    try:
        entry(argv)
    except SystemExit:
        return


def read_profile(profiler: cProfile.Profile) -> tuple[FunctionProfile, ...]:
    """
    Read the stats of a profiler that has run.

    :param cProfile.Profile profiler: A profiler with data.
    :returns: One record per function.
    :rtype: tuple[FunctionProfile, ...]
    """
    return to_functions(pstats.Stats(profiler))


def read_dump(path: Path) -> tuple[FunctionProfile, ...]:
    """
    Read a dump file written by `python -m cProfile -o <file>`.

    :param Path path: The dump file.
    :returns: One record per function.
    :rtype: tuple[FunctionProfile, ...]
    :raises OSError: If the file cannot be read.
    :raises TypeError: If the file is not a profile dump.
    """
    return to_functions(pstats.Stats(str(path)))


def to_functions(stats: pstats.Stats) -> tuple[FunctionProfile, ...]:
    """
    Turn pstats rows into records.

    :param pstats.Stats stats: The loaded stats.
    :returns: One record per function.
    :rtype: tuple[FunctionProfile, ...]
    """
    table = stats.stats  # type: ignore[attr-defined]
    return tuple(
        to_function(key, row[1], row[2], row[3]) for key, row in table.items()
    )


def to_function(
    key: tuple[str, int, str], ncalls: int, tottime: float, cumtime: float
) -> FunctionProfile:
    """
    Build one record from a pstats key and its numbers.

    Recursion can make the profiler's own time exceed its cumulative
    time by rounding, so the cumulative time is never below the own time.

    :param tuple[str, int, str] key: File, line and function name.
    :param int ncalls: The total number of calls.
    :param float tottime: Own time in seconds.
    :param float cumtime: Cumulative time in seconds.
    :returns: The record.
    :rtype: FunctionProfile
    """
    filename, line, name = key
    return FunctionProfile(
        module=module_of(filename),
        function=name,
        line=line,
        ncalls=ncalls,
        tottime=tottime,
        cumtime=max(cumtime, tottime),
    )


def module_of(filename: str) -> str:
    """
    Name the module of a profiled file.

    :param str filename: The path pstats reports; `~` for built-ins.
    :returns: `built-in`, the path after `/src/` or `/site-packages/`,
        or the path itself.
    :rtype: str
    """
    if filename == BUILT_IN_FILE:
        return BUILT_IN_MODULE
    for marker in SOURCE_MARKERS:
        _, found, tail = filename.rpartition(marker)
        if found and tail:
            return tail
    return filename


def build_tables(
    functions: Sequence[FunctionProfile],
    overhead_factor: float | None = None,
    top: int = TOP,
) -> ProfileTables:
    """
    Build the top tables by own time and by call count.

    :param Sequence[FunctionProfile] functions: Every function seen.
    :param float | None overhead_factor: The measured slowdown of the
        profiler, 1 or greater, or None when unknown.
    :param int top: How many rows per table, 1 or greater.
    :returns: The two tables, ties ordered by label.
    :rtype: ProfileTables
    :raises ValueError: If `top` is below 1 or the factor is below 1.
    """
    if top < 1:
        raise ValueError("top must be at least 1")
    if overhead_factor is not None and overhead_factor < 1:
        raise ValueError("overhead factor must be 1 or greater")
    total_s = sum(f.tottime for f in functions)
    total_calls = sum(f.ncalls for f in functions)
    by_time = sorted(functions, key=lambda f: (-f.tottime, f.label))
    by_calls = sorted(functions, key=lambda f: (-f.ncalls, f.label))
    return ProfileTables(
        by_own_time=rows(by_time[:top], total_s, lambda f: f.tottime),
        by_calls=rows(by_calls[:top], total_calls, lambda f: f.ncalls),
        total_s=total_s,
        overhead_factor=overhead_factor,
    )


def rows(
    functions: Sequence[FunctionProfile],
    total: float,
    value: Callable[[FunctionProfile], float],
) -> tuple[ProfileRow, ...]:
    """
    Pair each function with its share of the total.

    :param Sequence[FunctionProfile] functions: The kept functions.
    :param float total: What the shares divide by.
    :param Callable[[FunctionProfile], float] value: The number a share
        is taken of.
    :returns: The rows, in the order given; shares are 0 when the total
        is 0.
    :rtype: tuple[ProfileRow, ...]
    """
    return tuple(
        ProfileRow(f, value(f) / total if total else 0.0) for f in functions
    )
