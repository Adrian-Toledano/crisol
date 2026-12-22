"""Show how far a mutmut run has got, from its `mutants/` folder.

Standard library only. mutmut writes one `<module>.py.meta` file per
module under `mutants/`, with the exit code of every mutant (`null` while
it has not run). This script reads those files and never changes them, so
it does not alter what the run measures. It works on a run in progress and
on a finished one.

Run it with `python3 scripts/mutate_status.py [FILES...]`, add `--watch`
to print again every 10 seconds until the run ends. Name the files
of the run (as given to `make mutate`) to get the exact total: mutmut
writes a meta file for every module, and without the names only modules
with at least one result are counted.

The file is ordered constants, classes, then functions.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

MUTANTS_DIR = Path("mutants")
META_SUFFIX = ".meta"
KINDS = (
    "killed",
    "survived",
    "timeout",
    "suspicious",
    "other",
    "pending",
)
KILLED_CODES = frozenset({1, 3})
SURVIVED_CODES = frozenset({0})
TIMEOUT_CODES = frozenset({36, 24, -24, 152, 255})
OTHER_CODES = frozenset({5, 33, 34, 37})
# Code 2 means mutmut was interrupted on that mutant: it did not finish,
# so it counts as pending.
PENDING_CODES = frozenset({None, 2})


@dataclass(frozen=True, slots=True)
class ModuleStatus:
    """
    The mutants of one module.

    :ivar str name: The module path, such as `src/crisol/a.py`.
    :ivar dict[str, int] counts: Mutants per kind in `KINDS`.
    :ivar float modified: When the meta file was last written, in
        seconds since the epoch.
    """

    name: str
    counts: dict[str, int]
    modified: float

    @property
    def total(self) -> int:
        """
        Count every mutant of the module.

        :returns: The number of mutants.
        :rtype: int
        """
        return sum(self.counts.values())

    @property
    def done(self) -> int:
        """
        Count the mutants that have a result.

        :returns: The number of mutants that are not pending.
        :rtype: int
        """
        return self.total - self.counts["pending"]


@dataclass(frozen=True, slots=True)
class Environment:
    """
    The outside world of the script.

    :ivar Callable[[], float] clock: Returns seconds since the epoch.
    :ivar Callable[[str], None] say: Prints text.
    :ivar Callable[[float], None] sleep: Waits for some seconds.
    """

    clock: Callable[[], float]
    say: Callable[[str], None]
    sleep: Callable[[float], None]


@dataclass(frozen=True, slots=True)
class Timing:
    """
    How long a run has lasted and how long it may still take.

    :ivar float | None elapsed: Seconds since the mutants began to run,
        or None before mutmut finished collecting test statistics.
    :ivar float | None left: Seconds left, or None when unknown.
    :ivar bool resumed: True when results older than the start show that
        mutmut resumed or repeated an earlier run, so the time cannot be
        known.
    """

    elapsed: float | None
    left: float | None
    resumed: bool = False


@dataclass(frozen=True, slots=True)
class RunStatus:
    """
    The mutants of a whole run.

    :ivar tuple[ModuleStatus, ...] modules: The modules of the run.
    :ivar tuple[str, ...] missing: Named modules with no meta file yet.
    """

    modules: tuple[ModuleStatus, ...]
    missing: tuple[str, ...] = ()

    @property
    def counts(self) -> dict[str, int]:
        """
        Add up the mutants of every module, per kind.

        :returns: Mutants per kind in `KINDS`.
        :rtype: dict[str, int]
        """
        return {
            kind: sum(module.counts[kind] for module in self.modules)
            for kind in KINDS
        }

    @property
    def total(self) -> int:
        """
        Count every mutant of the run.

        :returns: The number of mutants.
        :rtype: int
        """
        return sum(module.total for module in self.modules)

    @property
    def done(self) -> int:
        """
        Count the mutants that have a result.

        :returns: The number of mutants that are not pending.
        :rtype: int
        """
        return sum(module.done for module in self.modules)

    @property
    def finished(self) -> bool:
        """
        Tell whether every mutant has a result.

        :returns: True when there are mutants, none is pending and no
            named module is still without a meta file.
        :rtype: bool
        """
        if self.missing:
            return False
        return self.total > 0 and self.done == self.total

    @property
    def last_write(self) -> float:
        """
        Find when mutmut last wrote a meta file of the run.

        :returns: Seconds since the epoch; 0 for a run with no modules.
        :rtype: float
        """
        return max((module.modified for module in self.modules), default=0.0)

    @property
    def current(self) -> str | None:
        """
        Name the module being worked on.

        :returns: The unfinished module whose meta file was written last,
            or None when nothing is pending.
        :rtype: str | None
        """
        unfinished = [m for m in self.modules if m.done < m.total]
        if not unfinished:
            return None
        return max(unfinished, key=lambda module: module.modified).name


def main(argv: Sequence[str], env: Environment) -> int:
    """
    Run the script.

    :param Sequence[str] argv: Command-line arguments.
    :param Environment env: The injected outside world.
    :returns: 0, or 2 when `--watch` is given without files.
    :rtype: int
    """
    args = parse_args(argv)
    files = split_files(args.files)
    if args.watch and not files:
        env.say("error: --watch needs FILES, the modules of the run")
        return 2
    run = show(args.folder, files, env)
    while args.watch and not run.finished:
        env.sleep(args.interval)
        run = show(args.folder, files, env)
    return 0


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The files, the folder, `--watch` and `--interval`.
    :rtype: argparse.Namespace
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="modules of the run")
    parser.add_argument("--folder", type=Path, default=MUTANTS_DIR)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval", type=float, default=10.0)
    return parser.parse_args(argv)


def split_files(words: Sequence[str]) -> tuple[str, ...]:
    """
    Split the file arguments at commas, as `make mutate FILES=` does,
    and drop a leading `./`.

    :param Sequence[str] words: The file arguments.
    :returns: The module paths.
    :rtype: tuple[str, ...]
    """
    parts = [part for word in words for part in word.split(",")]
    return tuple(part.removeprefix("./") for part in parts if part)


def show(folder: Path, files: Sequence[str], env: Environment) -> RunStatus:
    """
    Print the status of the run once.

    :param Path folder: The `mutants/` folder.
    :param Sequence[str] files: The module paths of the run.
    :param Environment env: The injected outside world.
    :returns: The run that was printed, so the caller decides on what
        the reader saw and not on a second read.
    :rtype: RunStatus
    """
    run = read_run(folder, files)
    timing = timing_of(run, run_started(folder), env.clock())
    env.say(format_status(run, timing if run.total else None))
    return run


def read_run(folder: Path, files: Sequence[str]) -> RunStatus:
    """
    Read the meta files of a run.

    :param Path folder: The `mutants/` folder.
    :param Sequence[str] files: The module paths of the run. When empty,
        every module with at least one result counts.
    :returns: The status of the run; empty when the folder is missing.
        Named modules without a meta file are listed as missing.
    :rtype: RunStatus
    """
    if files:
        modules = [read_named(folder, name) for name in files]
        found = tuple(m for m in modules if m is not None)
        known = {m.name for m in found}
        missing = tuple(name for name in files if name not in known)
        return RunStatus(found, missing)
    found = [
        read_module(path, name_of(folder, path)) for path in metas(folder)
    ]
    return RunStatus(tuple(m for m in found if m.done > 0))


def read_named(folder: Path, name: str) -> ModuleStatus | None:
    """
    Read the meta file of one named module.

    :param Path folder: The `mutants/` folder.
    :param str name: The module path.
    :returns: The status, or None when mutmut has not written its file.
    :rtype: ModuleStatus | None
    """
    path = folder / f"{name}{META_SUFFIX}"
    if not path.is_file():
        return None
    return read_module(path, name)


def metas(folder: Path) -> list[Path]:
    """
    List the meta files under a folder.

    :param Path folder: The `mutants/` folder.
    :returns: The meta files in name order; empty when the folder is
        missing.
    :rtype: list[Path]
    """
    return sorted(folder.rglob(f"*{META_SUFFIX}"))


def name_of(folder: Path, path: Path) -> str:
    """
    Turn a meta file path into a module path.

    :param Path folder: The `mutants/` folder.
    :param Path path: A meta file under it.
    :returns: The module path, such as `src/crisol/a.py`.
    :rtype: str
    """
    relative = path.relative_to(folder).as_posix()
    return relative.removesuffix(META_SUFFIX)


def read_module(path: Path, name: str) -> ModuleStatus:
    """
    Count the mutants in one meta file.

    :param Path path: The meta file.
    :param str name: The module path to report.
    :returns: The status; zero mutants when the file is half written.
    :rtype: ModuleStatus
    """
    counts = dict.fromkeys(KINDS, 0)
    for code in read_codes(path).values():
        counts[classify(code)] += 1
    return ModuleStatus(name, counts, path.stat().st_mtime)


def read_codes(path: Path) -> dict[str, int | None]:
    """
    Read the exit code of every mutant in a meta file.

    :param Path path: The meta file.
    :returns: Exit code by mutant name; empty when the file is not valid
        JSON, which happens while mutmut is writing it.
    :rtype: dict[str, int | None]
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    codes = data.get("exit_code_by_key") if isinstance(data, dict) else None
    return codes if isinstance(codes, dict) else {}


def classify(code: int | None) -> str:
    """
    Name the kind of a mutant from its exit code, as mutmut does.

    :param int | None code: The exit code, None before the mutant ran.
    :returns: One of `KINDS`. Codes mutmut does not know are
        `suspicious`.
    :rtype: str
    """
    groups = (
        (KILLED_CODES, "killed"),
        (SURVIVED_CODES, "survived"),
        (TIMEOUT_CODES, "timeout"),
        (OTHER_CODES, "other"),
        (PENDING_CODES, "pending"),
    )
    for codes, kind in groups:
        if code in codes:
            return kind
    return "suspicious"


def run_started(folder: Path) -> float | None:
    """
    Find when the mutants began to run.

    mutmut writes `mutmut-stats.json` when it has collected the test
    statistics, just before it runs the first mutant.

    :param Path folder: The `mutants/` folder.
    :returns: Seconds since the epoch, or None when the file is missing.
    :rtype: float | None
    """
    try:
        return (folder / "mutmut-stats.json").stat().st_mtime
    except OSError:
        return None


def timing_of(run: RunStatus, started: float | None, now: float) -> Timing:
    """
    Work out the elapsed time and the time left of a run.

    :param RunStatus run: The status of the run.
    :param float | None started: When the mutants began to run, or None
        when that is not known yet.
    :param float now: The clock, in seconds since the epoch.
    :returns: The timing. A finished run stops at its last write and has
        nothing left. A resumed run has no elapsed time and no estimate.
    :rtype: Timing
    """
    if started is not None and is_resumed(run, started):
        return Timing(None, 0.0 if run.finished else None, resumed=True)
    if started is None:
        return Timing(None, 0.0 if run.finished else None)
    end = run.last_write if run.finished else now
    elapsed = max(end - started, 0.0)
    if run.finished:
        return Timing(elapsed=elapsed, left=0.0)
    remaining = run.total - run.done
    return Timing(elapsed, time_left(elapsed, run.done, remaining))


def is_resumed(run: RunStatus, started: float) -> bool:
    """
    Tell whether some results are older than the start of the run.

    mutmut reuses `mutmut-stats.json` and keeps old results, so the
    modification time of the stats file is then not the start of this
    run.

    :param RunStatus run: The status of the run.
    :param float started: The modification time of the stats file.
    :returns: True when a module with results was last written before it.
    :rtype: bool
    """
    return any(m.done > 0 and m.modified < started for m in run.modules)


def time_left(elapsed: float, done: int, remaining: int) -> float | None:
    """
    Estimate the time left from the rate so far.

    :param float elapsed: Seconds since the mutants began to run.
    :param int done: Mutants with a result.
    :param int remaining: Mutants still pending.
    :returns: Seconds left, or None when fewer than five mutants are done
        or no time has passed, because the rate would be a guess.
    :rtype: float | None
    """
    min_done = 5
    if done < min_done or elapsed <= 0:
        return None
    return elapsed / done * remaining


def format_status(run: RunStatus, timing: Timing | None = None) -> str:
    """
    Describe a run in a few lines.

    :param RunStatus run: The status of the run.
    :param Timing | None timing: The elapsed time and the time left, or
        None to leave them out.
    :returns: The mutants done of total with the share and the state,
        the counts, the module being worked on while the run lasts and
        the timing.
    :rtype: str
    """
    if run.total == 0:
        return "no mutants found yet"
    lines = [progress_line(run), counts_line(run)]
    if run.current is not None:
        lines.append(f"module {run.current}")
    if timing is not None:
        lines.append(timing_line(timing))
    return "\n".join(lines)


def progress_line(run: RunStatus) -> str:
    """
    Write the mutants done of total, the share and the state.

    :param RunStatus run: The status of the run, with mutants.
    :returns: A line such as `mutants 7/10 (70%), running`.
    :rtype: str
    """
    share = round(100 * run.done / run.total)
    state = "finished" if run.finished else "running"
    return f"mutants {run.done}/{run.total} ({share}%), {state}"


def counts_line(run: RunStatus) -> str:
    """
    Write the count of each kind of result.

    :param RunStatus run: The status of the run.
    :returns: A line such as `killed 3, survived 1, timed out 0, ...`.
    :rtype: str
    """
    labels = (
        ("killed", "killed"),
        ("survived", "survived"),
        ("timeout", "timed out"),
        ("suspicious", "suspicious"),
        ("other", "other"),
    )
    counts = run.counts
    return ", ".join(f"{label} {counts[kind]}" for kind, label in labels)


def timing_line(timing: Timing) -> str:
    """
    Write the elapsed time and the time left.

    :param Timing timing: The timing of the run.
    :returns: A line such as `elapsed 2m05s, left about 1h01m`.
    :rtype: str
    """
    if timing.resumed:
        if timing.left == 0:
            return "elapsed unknown, resumed run"
        return "elapsed unknown, left unknown, resumed run"
    if timing.elapsed is None and timing.left == 0:
        return "elapsed unknown"
    if timing.elapsed is None:
        return "elapsed unknown, mutmut is collecting test statistics"
    elapsed = format_duration(timing.elapsed)
    if timing.left is None:
        return f"elapsed {elapsed}, left unknown"
    if timing.left == 0:
        return f"elapsed {elapsed}, nothing left"
    return f"elapsed {elapsed}, left about {format_duration(timing.left)}"


def format_duration(seconds: float) -> str:
    """
    Write a duration as seconds, minutes or hours.

    :param float seconds: The duration.
    :returns: `45s`, `2m10s` or `1h01m`.
    :rtype: str
    """
    minute, hour = 60, 3600
    whole = round(seconds)
    if whole < minute:
        return f"{whole}s"
    if whole < hour:
        return f"{whole // minute}m{whole % minute:02d}s"
    return f"{whole // hour}h{whole % hour // minute:02d}m"


def real_environment() -> Environment:
    """
    Build the environment of a real run.

    :returns: The clock, output and sleep of this machine.
    :rtype: Environment
    """
    return Environment(clock=time.time, say=print, sleep=time.sleep)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:], real_environment()))
    except KeyboardInterrupt:
        sys.exit(0)
