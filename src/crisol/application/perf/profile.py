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
from pathlib import Path

from crisol.domain.perf import FunctionProfile

BUILT_IN_FILE = "~"
BUILT_IN_MODULE = "built-in"
SOURCE_MARKERS = ("/src/", "/site-packages/")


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
