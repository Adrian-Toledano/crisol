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
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from crisol.domain.perf import FunctionProfile, PerfSummary

BUILT_IN_FILE = "~"
BUILT_IN_MODULE = "built-in"
SOURCE_MARKERS = ("/src/", "/site-packages/")
TOP = 20
TOOLING_GROUP = "tooling"
DURATION_LINE = re.compile(
    r"^(?P<seconds>\d+(?:\.\d+)?)s\s+(?P<phase>call|setup|teardown)\s+"
    r"(?P<test_id>\S.*)$"
)
SUMMARY_LINE = re.compile(
    r"(?:(?P<passed>\d+) passed.*)? in (?P<seconds>\d+(?:\.\d+)?)s"
)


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


@dataclass(frozen=True, slots=True)
class OutputResult:
    """
    What a finished command left behind.

    :ivar int returncode: The exit code.
    :ivar str stdout: The captured standard output.
    """

    returncode: int
    stdout: str


class OutputRunner(Protocol):
    """
    An injection point of the profile tools: runs a command line to its
    end and returns its output.

    It is not a port of the domain: only this module and its tests use
    it, and `bootstrap.py` does not implement it. A test passes a fake so
    no process starts. It blocks until the process exits and never raises
    for a non-zero exit code. `probe_durations` and `parse_durations` that
    use it are not wired into any command yet.
    """

    def run(self, command: Sequence[str]) -> OutputResult:
        """
        Run the command.

        :param Sequence[str] command: The command line.
        :returns: The exit code and the standard output.
        :rtype: OutputResult
        """
        ...


@dataclass(frozen=True, slots=True)
class SlowTest:
    """
    One line of `pytest --durations`.

    :ivar float seconds: The time of the phase.
    :ivar str phase: `call`, `setup` or `teardown`.
    :ivar str test_id: The pytest node id.
    """

    seconds: float
    phase: str
    test_id: str


@dataclass(frozen=True, slots=True)
class DurationsReport:
    """
    The slowest tests and the totals of one pytest run.

    :ivar tuple[SlowTest, ...] tests: The slowest phases, as pytest
        printed them (slowest first).
    :ivar float total_s: The suite time from the last summary line.
    :ivar int passed: How many tests passed, zero when not printed.
    """

    tests: tuple[SlowTest, ...]
    total_s: float
    passed: int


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


def probe_durations(
    runner: OutputRunner, command: Sequence[str], suite: str
) -> tuple[PerfSummary, ...]:
    """
    Run a pytest command once and summarize its time and slowest tests.

    :param OutputRunner runner: Runs the command.
    :param Sequence[str] command: A pytest command line that includes
        `--durations`.
    :param str suite: The suite label, such as `fast` or `slow`.
    :returns: The suite total first, then one row per slow test, all in
        group tooling; one failed row when the output cannot be read.
    :rtype: tuple[PerfSummary, ...]
    """
    result = runner.run(command)
    name = f"{TOOLING_GROUP}.suite.{suite}"
    try:
        report = parse_durations(result.stdout)
    except ValueError as error:
        return (single_row(name, 0.0, "failed", str(error)),)
    status, note = exit_status(result.returncode, report)
    rows = [single_row(name, report.total_s, status, note)]
    for test in report.tests:
        test_name = f"{TOOLING_GROUP}.test.{test.phase}.{test.test_id}"
        rows.append(single_row(test_name, test.seconds, status, ""))
    return tuple(rows)


def exit_status(returncode: int, report: DurationsReport) -> tuple[str, str]:
    """
    Say whether the run was clean.

    :param int returncode: The exit code of pytest.
    :param DurationsReport report: What was parsed.
    :returns: Status `ok` and the pass count, or `partial` and the exit
        code.
    :rtype: tuple[str, str]
    """
    if returncode == 0:
        return "ok", f"{report.passed} passed"
    return "partial", f"exit code {returncode}"


def single_row(
    name: str, seconds: float, status: str, note: str
) -> PerfSummary:
    """
    Build the summary of one measured run (n is 1).

    :param str name: The probe name.
    :param float seconds: The measured time.
    :param str status: One of the summary statuses.
    :param str note: Free text.
    :returns: The summary in group tooling.
    :rtype: PerfSummary
    """
    return PerfSummary(
        probe=name,
        group=TOOLING_GROUP,
        n=1,
        warmup=0,
        min_s=seconds,
        median_s=seconds,
        max_s=seconds,
        status=status,
        note=note,
    )


def parse_durations(text: str) -> DurationsReport:
    """
    Parse the text of `pytest --durations=N`.

    Lines that are not duration lines are skipped. The suite time comes
    from the last line that ends in `in <seconds>s`.

    :param str text: The standard output of pytest.
    :returns: The slow tests and the totals.
    :rtype: DurationsReport
    :raises ValueError: If there is no summary line.
    """
    lines = text.splitlines()
    matches = [DURATION_LINE.match(line.strip()) for line in lines]
    tests = tuple(
        SlowTest(float(m["seconds"]), m["phase"], m["test_id"].strip())
        for m in matches
        if m is not None
    )
    total_s, passed = read_summary(lines)
    return DurationsReport(tests, total_s, passed)


def read_summary(lines: Sequence[str]) -> tuple[float, int]:
    """
    Find the pytest summary line, searching from the end.

    :param Sequence[str] lines: The output lines.
    :returns: The suite seconds and the number passed (0 when absent).
    :rtype: tuple[float, int]
    :raises ValueError: If no line is a summary.
    """
    for line in reversed(lines):
        found = SUMMARY_LINE.search(line.strip("= "))
        if found and not DURATION_LINE.match(line.strip()):
            return float(found["seconds"]), int(found["passed"] or 0)
    raise ValueError("no pytest summary line found")
