"""Run `make mutate` module by module and show how far it has got.

Standard library only. `make mutate` prints mutmut's progress as text such
as `<done>/<total>` and says nothing about modules or time. This script
runs `make mutate FILES=<module>` once per module, so the modules are
counted exactly, and prints one line when the progress changes: modules
done of total, mutants tested of the total known so far, the elapsed time
and the time left. The time left comes from the share of work done so far
(finished modules plus the part of the current one) and is a guess: a
module with many mutants makes it jump.

Since 1.0.3 each `make mutate` regenerates `mutants/` with only its own
module mutated, so after several modules `mutants/` shows the last one's
code. With more than one module the script ends with a note saying so.

It also appends one line per module to a timing log (CSV), so the next
run can be planned from real durations.

Run it with `python3 scripts/mutate_progress.py a.py b.py`. The
runner, the clock and the output are injected, so the tests never start
`make`.

The file is ordered constants, classes, then functions.
"""

import argparse
import csv
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PROGRESS = re.compile(r"(?<![\w/.\-])(\d+)/(\d+)(?![\w/.\-])")
LOG_COLUMNS = ("timestamp", "module", "mutants", "seconds", "exit_code")
PERF_DIR_VARIABLE = "CRISOL_PERF_DIR"
DEFAULT_PERF_DIR = "~/.local/share/crisol/perf"
LOG_NAME = "mutate_progress.csv"
MAKE = ("make", "mutate")
LAST_ONLY_NOTE = (
    "note: mutants/ now holds the mutated code of the last module only; "
    "to show a survivor of an earlier module run make mutate FILES=<module>"
)
SEPARATORS = "\r\n"
READ_SIZE = 4096
MINUTE = 60
HOUR = 3600

Runner = Callable[[Sequence[str], Callable[[str], None]], int]
"""Run a command, give each whole output segment to the callback, return
the exit code."""


@dataclass(frozen=True, slots=True)
class Progress:
    """
    One reading of mutmut's counter.

    :ivar int done: Mutants tested.
    :ivar int total: Mutants to test, 1 or greater.
    """

    done: int
    total: int


@dataclass(frozen=True, slots=True)
class Environment:
    """
    The outside world of the script.

    :ivar Runner runner: Runs a command and streams its output.
    :ivar Callable[[], float] clock: Returns seconds.
    :ivar Callable[[str], None] say: Prints one line.
    :ivar Callable[[], str] now: Returns the time for the log.
    """

    runner: Runner
    clock: Callable[[], float]
    say: Callable[[str], None]
    now: Callable[[], str]


@dataclass(slots=True)
class State:
    """
    How far the whole run has got.

    :ivar int modules_total: How many modules will run.
    :ivar int modules_done: How many have finished.
    :ivar int mutants_done: Mutants tested in finished modules.
    :ivar Progress | None current: The latest reading of the module
        running, None before the first one.
    :ivar float started: The clock when the run began.
    """

    modules_total: int
    started: float
    modules_done: int = 0
    mutants_done: int = 0
    current: Progress | None = None


def main(argv: Sequence[str], env: Environment) -> int:
    """
    Run the script.

    :param Sequence[str] argv: Command-line arguments.
    :param Environment env: The injected outside world.
    :returns: 0 on success, 1 when a module failed, 2 on a usage error.
    :rtype: int
    """
    args = parse_args(argv)
    if not args.files:
        env.say("usage: mutate_progress.py FILES... [--log PATH]")
        return 2
    code = run(args.files, args.log, env)
    if len(args.files) > 1:
        env.say(LAST_ONLY_NOTE)
    return code


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The files and the log path.
    :rtype: argparse.Namespace
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="modules to mutate")
    parser.add_argument("--log", type=Path, default=default_log(os.environ))
    return parser.parse_args(argv)


def default_log(environ: Mapping[str, str]) -> Path:
    """
    Name the timing log, in the folder `crisol perf` uses.

    :param Mapping[str, str] environ: The environment variables.
    :returns: `mutate_progress.csv` in `CRISOL_PERF_DIR`, or in the
        default folder.
    :rtype: Path
    """
    folder = environ.get(PERF_DIR_VARIABLE) or DEFAULT_PERF_DIR
    return Path(folder).expanduser() / LOG_NAME


def run(files: Sequence[str], log: Path, env: Environment) -> int:
    """
    Mutate each module in turn, printing progress and logging times.

    :param Sequence[str] files: The modules, in run order.
    :param Path log: The timing log.
    :param Environment env: The injected outside world.
    :returns: 0 when every module passed, else 1.
    :rtype: int
    """
    state = State(modules_total=len(files), started=env.clock())
    failed = 0
    for file in files:
        failed += run_module(file, state, log, env) != 0
    if files:
        env.say(progress_line(state, env.clock()))
    return 1 if failed else 0


def run_module(file: str, state: State, log: Path, env: Environment) -> int:
    """
    Run `make mutate` for one module and log its time.

    :param str file: The module path.
    :param State state: The progress of the whole run, updated.
    :param Path log: The timing log.
    :param Environment env: The injected outside world.
    :returns: The exit code of `make`.
    :rtype: int
    """
    state.current = None
    begun = env.clock()
    code = env.runner(
        (*MAKE, f"FILES={file}"), lambda text: on_text(text, state, env)
    )
    seconds = env.clock() - begun
    mutants = 0 if state.current is None else state.current.total
    append_log(log, (env.now(), file, str(mutants), str(seconds), str(code)))
    state.modules_done += 1
    state.mutants_done += mutants
    state.current = None
    return code


def on_text(text: str, state: State, env: Environment) -> None:
    """
    Take one output segment: a changed reading prints a progress line.

    :param str text: One segment of the output.
    :param State state: The progress of the whole run, updated.
    :param Environment env: The injected outside world.
    :returns: Nothing.
    :rtype: None
    """
    reading = parse_progress(text)
    if reading is None or reading == state.current:
        return
    state.current = reading
    env.say(progress_line(state, env.clock()))


def parse_progress(text: str) -> Progress | None:
    """
    Read mutmut's `<done>/<total>` counter, conservatively.

    :param str text: One segment of the output.
    :returns: The reading, or None when the text has no clean counter
        (done above total, a zero total, a number inside a path or date).
    :rtype: Progress | None
    """
    found = PROGRESS.search(text)
    if found is None:
        return None
    done, total = int(found[1]), int(found[2])
    if total < 1 or done > total:
        return None
    return Progress(done, total)


def progress_line(state: State, now: float) -> str:
    """
    Describe how far the run has got.

    :param State state: The progress of the whole run.
    :param float now: The clock.
    :returns: One line with modules, mutants, elapsed time and time left.
    :rtype: str
    """
    elapsed = now - state.started
    current = state.current
    tested = state.mutants_done + (0 if current is None else current.done)
    known = state.mutants_done + (0 if current is None else current.total)
    left = time_left(elapsed, share_done(state))
    left_text = "unknown" if left is None else f"about {format_duration(left)}"
    return (
        f"modules {state.modules_done}/{state.modules_total}, "
        f"mutants {tested}/{known}, "
        f"elapsed {format_duration(elapsed)}, left {left_text}"
    )


def share_done(state: State) -> float:
    """
    Compute the share of the modules done, counting part of the current.

    :param State state: The progress of the whole run.
    :returns: A number from 0 to 1.
    :rtype: float
    """
    current = state.current
    part = 0.0 if current is None else current.done / current.total
    return (state.modules_done + part) / state.modules_total


def time_left(elapsed: float, share: float) -> float | None:
    """
    Estimate the time left from the rate so far.

    :param float elapsed: Seconds since the start.
    :param float share: The share of work done, 0 to 1.
    :returns: Seconds left, or None when nothing is done yet.
    :rtype: float | None
    """
    if share <= 0:
        return None
    return elapsed * (1 - share) / share


def format_duration(seconds: float) -> str:
    """
    Write a duration as seconds, minutes or hours.

    :param float seconds: The duration.
    :returns: `45s`, `2m10s` or `1h01m`.
    :rtype: str
    """
    whole = round(seconds)
    if whole < MINUTE:
        return f"{whole}s"
    if whole < HOUR:
        return f"{whole // MINUTE}m{whole % MINUTE:02d}s"
    return f"{whole // HOUR}h{whole % HOUR // MINUTE:02d}m"


def append_log(path: Path, cells: Sequence[str]) -> None:
    """
    Add one line to the timing log, writing the header for a new file.

    :param Path path: The CSV file.
    :param Sequence[str] cells: The cells, in the order of `LOG_COLUMNS`.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(LOG_COLUMNS)
        writer.writerow(cells)


def split_segments(pending: str, chunk: str) -> tuple[list[str], str]:
    """
    Cut output into whole segments at carriage returns and newlines.

    mutmut redraws its counter with carriage returns, so those end a
    segment too.

    :param str pending: The unfinished tail kept from before.
    :param str chunk: The newly read text.
    :returns: The finished non-empty segments and the new tail.
    :rtype: tuple[list[str], str]
    """
    parts = re.split(f"[{SEPARATORS}]", pending + chunk)
    tail = parts.pop()
    return [part for part in parts if part], tail


def subprocess_runner(
    command: Sequence[str], on_text: Callable[[str], None]
) -> int:
    """
    Run a command for real, streaming its output as it is printed.

    :param Sequence[str] command: The command line.
    :param Callable[[str], None] on_text: Receives each whole segment.
    :returns: The exit code.
    :rtype: int
    """
    with subprocess.Popen(
        list(command), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as process:
        assert process.stdout is not None
        pending = ""
        while chunk := process.stdout.read1(READ_SIZE):
            segments, pending = split_segments(
                pending, chunk.decode(errors="replace")
            )
            for segment in segments:
                on_text(segment)
        if pending:
            on_text(pending)
        return process.wait()


def real_environment() -> Environment:
    """
    Build the environment of a real run.

    :returns: The runner, clock, output and time of this machine.
    :rtype: Environment
    """
    return Environment(
        runner=subprocess_runner,
        clock=time.monotonic,
        say=print,
        now=lambda: datetime.now().isoformat(timespec="seconds"),
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_environment()))
