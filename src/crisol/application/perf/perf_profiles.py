"""Profile `crisol` commands and keep the result in `profile.csv`.

A command runs in this process under `cProfile` (the entry point is
injected). The commands that read recorded data get that data from
`tests/fixtures/perf`, through arguments and environment values, so a
profile never reads the user's own results. The test suite is profiled
around pytest with `python -m cProfile`. The profiling overhead of an
in-process command is measured by timing the plain command against the
profiled one as children.

The file is ordered constants, then functions.
"""

import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from crisol.application.perf.perf_parts import PerfError, PerfParts
from crisol.application.perf.profile import (
    profile_command,
    read_dump,
)
from crisol.application.perf.profile_csv import (
    ProfileCsvRow,
    append_profile,
    read_profile_rows,
    select_run,
)
from crisol.application.perf.timer import time_runs
from crisol.domain.perf import FunctionProfile

PLAN_FILE = "config/tune/ctx-kv-batch.yaml"
SUITE_COMMAND = ("-m", "pytest", "-m", "not slow", "-q")
MAX_STORED_FUNCTIONS = 200
OVERHEAD_RUNS = 3
OVERHEAD_WARMUP = 1
NO_FIXTURE = (
    "the recorded input {path} is missing; run `crisol perf profile` "
    "from the repository folder"
)
NO_DUMP = "no profile was written by the command: {line}"


def profile_functions(
    parts: PerfParts,
    name: str,
    arguments: Sequence[str],
    in_process: bool,
) -> tuple[FunctionProfile, ...]:
    """
    Profile one command and return every function seen.

    :param PerfParts parts: The adapters and files.
    :param str name: The command name, such as `tune plan`.
    :param Sequence[str] arguments: The arguments after `crisol`.
    :param bool in_process: True to run it here under `cProfile`; False
        for the test suite, run around pytest.
    :returns: One record per function.
    :rtype: tuple[FunctionProfile, ...]
    :raises PerfError: If a recorded input is missing or the suite wrote
        no profile.
    """
    if not in_process:
        return profile_suite(parts)
    argv, env = command_inputs(parts, name, arguments)
    return profile_command(lambda args: parts.entry(args, env), argv)


def profile_suite(parts: PerfParts) -> tuple[FunctionProfile, ...]:
    """
    Run the fast test suite once under `python -m cProfile`.

    :param PerfParts parts: The adapters and files.
    :returns: One record per function.
    :rtype: tuple[FunctionProfile, ...]
    :raises PerfError: If the run wrote no profile.
    """
    with tempfile.TemporaryDirectory() as folder:
        dump = Path(folder) / "suite.prof"
        line = (
            parts.python,
            "-m",
            "cProfile",
            "-o",
            str(dump),
            *SUITE_COMMAND,
        )
        parts.commands.run(line)
        try:
            return read_dump(dump)
        except (OSError, TypeError, EOFError) as error:
            raise PerfError(NO_DUMP.format(line=" ".join(line))) from error


def command_inputs(
    parts: PerfParts, name: str, arguments: Sequence[str]
) -> tuple[tuple[str, ...], dict[str, str]]:
    """
    Complete a command with the recorded input it needs.

    :param PerfParts parts: The adapters and files.
    :param str name: The command name.
    :param Sequence[str] arguments: The arguments after `crisol`.
    :returns: The full arguments and the environment values to set.
    :rtype: tuple[tuple[str, ...], dict[str, str]]
    :raises PerfError: If a recorded input is missing.
    """
    fixtures = parts.files.fixtures
    argv = tuple(arguments)
    if name == "tune plan":
        return (*argv, PLAN_FILE), {}
    if name == "tune report":
        experiment = existing(fixtures / "tune_experiment.yaml")
        results = existing(fixtures / "tune")
        return (*argv, str(experiment)), {"CRISOL_TUNE_DIR": str(results)}
    if name == "bench report":
        return argv, {
            "CRISOL_BENCH_CSV": str(existing(fixtures / "bench.csv"))
        }
    if name == "bench eval report":
        return argv, {"CRISOL_EVAL_CSV": str(existing(fixtures / "eval.csv"))}
    return argv, {}


def existing(path: Path) -> Path:
    """
    Check that a recorded input exists.

    :param Path path: The file or folder.
    :returns: The same path, absolute.
    :rtype: Path
    :raises PerfError: If it does not exist.
    """
    if not path.exists():
        raise PerfError(NO_FIXTURE.format(path=path))
    return path.resolve()


def profile_overhead(
    parts: PerfParts,
    name: str,
    arguments: Sequence[str],
    in_process: bool,
) -> float | None:
    """
    Measure how many times the profiler slows a command.

    The plain command and the profiled one run as children, three
    measured runs after one warmup each, and the factor is the ratio of
    their medians. The test suite is not run twice for this.

    :param PerfParts parts: The adapters and files.
    :param str name: The command name.
    :param Sequence[str] arguments: The arguments after `crisol`.
    :param bool in_process: False for the test suite.
    :returns: The factor, never below 1 (a profiler cannot speed a command
        up, so a ratio under 1 is run-to-run noise), or None for the suite
        or when the plain run took no time.
    :rtype: float | None
    :raises PerfError: If a recorded input is missing.
    """
    if not in_process:
        return None
    argv, env = command_inputs(parts, name, arguments)
    prefix = env_prefix(env)
    plain = (*prefix, "crisol", *argv)
    dump = (parts.python, "-m", "cProfile", "-o", os.devnull)
    profiled = (*prefix, *dump, parts.crisol_script, *argv)
    plain_s = median_seconds(parts, plain)
    profiled_s = median_seconds(parts, profiled)
    if plain_s <= 0:
        return None
    return max(1.0, round(profiled_s / plain_s, 2))


def env_prefix(env: Mapping[str, str]) -> tuple[str, ...]:
    """
    Write environment values as an `env` command prefix.

    :param Mapping[str, str] env: The values.
    :returns: Nothing when empty, else `env NAME=value ...`.
    :rtype: tuple[str, ...]
    """
    if not env:
        return ()
    return ("env", *(f"{name}={value}" for name, value in env.items()))


def median_seconds(parts: PerfParts, command: Sequence[str]) -> float:
    """
    Time a command as a child and return the median.

    :param PerfParts parts: The adapters and files.
    :param Sequence[str] command: The command line.
    :returns: The median of the measured runs, in seconds.
    :rtype: float
    """
    samples = time_runs(
        lambda: parts.commands.run(command),
        parts.stack.clock,
        OVERHEAD_RUNS,
        OVERHEAD_WARMUP,
    )
    times = sorted(sample.seconds for sample in samples)
    return times[len(times) // 2]


def save_profile(
    parts: PerfParts,
    name: str,
    functions: Sequence[FunctionProfile],
    overhead_factor: float | None,
) -> None:
    """
    Append the functions of one command to `profile.csv`.

    Only the busiest are stored: the top `MAX_STORED_FUNCTIONS` by own
    time plus the top `MAX_STORED_FUNCTIONS` by calls, each function
    once, so a long suite run does not add tens of thousands of lines.

    :param PerfParts parts: The adapters and files.
    :param str name: The command name.
    :param Sequence[FunctionProfile] functions: Every function seen.
    :param float | None overhead_factor: The profiling slowdown, or None.
    :returns: Nothing.
    :rtype: None
    :raises PerfCsvError: If the file's header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    facts = parts.facts
    stamp, sha, machine = facts.now(), facts.git_sha(), facts.machine()
    rows = [
        ProfileCsvRow(
            function=function,
            command=name,
            timestamp=stamp,
            git_sha=sha,
            crisol_version=facts.version,
            machine=machine,
            overhead_factor=overhead_factor,
        )
        for function in busiest(functions)
    ]
    append_profile(parts.files.profile_csv, rows, parts.files.write_file)


def busiest(
    functions: Sequence[FunctionProfile],
) -> tuple[FunctionProfile, ...]:
    """
    Keep the functions that rank high by own time or by calls.

    :param Sequence[FunctionProfile] functions: Every function seen.
    :returns: The top `MAX_STORED_FUNCTIONS` by own time and the top by
        calls, each once, in the order they were given.
    :rtype: tuple[FunctionProfile, ...]
    """
    if len(functions) <= MAX_STORED_FUNCTIONS:
        return tuple(functions)
    by_time = sorted(functions, key=lambda f: f.tottime, reverse=True)
    by_calls = sorted(functions, key=lambda f: f.ncalls, reverse=True)
    top = MAX_STORED_FUNCTIONS
    keep = {id(item) for item in (*by_time[:top], *by_calls[:top])}
    return tuple(item for item in functions if id(item) in keep)


def read_profile_rows_of(
    parts: PerfParts, sha: str | None
) -> tuple[ProfileCsvRow, ...]:
    """
    Read the profile rows of one run.

    :param PerfParts parts: The adapters and files.
    :param str | None sha: The commit, or None for the latest run of
        each command.
    :returns: The rows; empty when there are none.
    :rtype: tuple[ProfileCsvRow, ...]
    :raises PerfCsvError: If the file cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    return select_run(read_profile_rows(parts.files.profile_csv), sha)
