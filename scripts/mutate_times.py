"""Show where the time of a mutmut run went, from its `mutants/` folder.

Standard library only. mutmut writes, per module, a `<module>.py.meta`
file with the seconds each mutant took (`durations_by_key`) next to its
exit code, and `mutants/mutmut-stats.json` with the seconds of the stats
phase (`stats_time`) and the tests that cover each function. This script
only reads those files, so it does not alter what the run measures. It
works on a finished run and on one in progress (mutants without a result
are left out).

Run it with `python3 scripts/mutate_times.py [FILES...]`. Name the files of
the run (as given to `make mutate`) to leave out the other modules. Add
`--csv PATH` to append one row per module to a CSV file, so runs can be
compared over time; without it nothing is written.

The file is ordered constants, classes, then functions.
"""

import argparse
import csv
import json
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from mutmut_codes import classify

MUTANTS_DIR = Path("mutants")
META_SUFFIX = ".meta"
STATS_NAME = "mutmut-stats.json"
TOP_COUNT = 5


@dataclass(frozen=True, slots=True)
class Mutant:
    """
    One mutant that has run.

    :ivar str key: The mutant name, such as `pkg.mod.x_f__mutmut_3`.
    :ivar str module: The module path it belongs to.
    :ivar float seconds: How long it took.
    :ivar str kind: `killed`, `survived`, `timeout` or `other`.
    """

    key: str
    module: str
    seconds: float
    kind: str

    @property
    def function(self) -> str:
        """
        Name the mutated function as the stats file does.

        :returns: The key without the `__mutmut_N` suffix.
        :rtype: str
        """
        separator = "__mutmut_"
        return self.key.rsplit(separator, 1)[0]


@dataclass(frozen=True, slots=True)
class ModuleTimes:
    """
    The time of one module.

    :ivar str name: The module path.
    :ivar int mutants: Mutants that ran.
    :ivar float seconds: Their total seconds.
    :ivar Mutant slowest: The slowest mutant.
    """

    name: str
    mutants: int
    seconds: float
    slowest: Mutant

    @property
    def mean(self) -> float:
        """
        Average the seconds per mutant.

        :returns: Seconds per mutant.
        :rtype: float
        """
        return self.seconds / self.mutants


@dataclass(frozen=True, slots=True)
class Stats:
    """
    What the stats file holds.

    :ivar float | None baseline: Seconds of the stats phase, if known.
    :ivar dict[str, int] | None tests: Covering tests per function, or
        None when the file has none.
    """

    baseline: float | None
    tests: dict[str, int] | None


@dataclass(frozen=True, slots=True)
class Report:
    """
    The time of a whole run.

    :ivar tuple[ModuleTimes, ...] modules: One entry per module.
    :ivar float total_seconds: Seconds of every mutant.
    :ivar float | None baseline: Seconds of the stats phase, if known.
    :ivar tuple[int, float, int] | None tests_per_function: Min, median
        and max of the tests covering each mutated function, or None.
    :ivar dict[str, float] by_kind: Seconds per result kind.
    :ivar tuple[Mutant, ...] slowest: The slowest mutants, slowest first.
    :ivar tuple[str, ...] missing: Named files with no meta file.
    """

    modules: tuple[ModuleTimes, ...]
    total_seconds: float
    baseline: float | None
    tests_per_function: tuple[int, float, int] | None
    by_kind: dict[str, float]
    slowest: tuple[Mutant, ...]
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Environment:
    """
    The outside world of the script.

    :ivar Callable[[str], None] say: Prints text.
    :ivar Callable[[], str] today: Returns today's date as ISO text.
    """

    say: Callable[[str], None]
    today: Callable[[], str]


def main(argv: Sequence[str], env: Environment) -> int:
    """
    Run the script.

    :param Sequence[str] argv: Command-line arguments.
    :param Environment env: The injected outside world.
    :returns: 0.
    :rtype: int
    """
    args = parse_args(argv)
    report = read_report(args.folder, split_files(args.files))
    env.say(format_report(report))
    if args.csv is not None:
        append_csv(args.csv, env.today(), report)
    return 0


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The files, `--folder` and `--csv`.
    :rtype: argparse.Namespace
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="modules of the run")
    parser.add_argument("--folder", type=Path, default=MUTANTS_DIR)
    parser.add_argument("--csv", type=Path, default=None)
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


def read_report(folder: Path, files: Sequence[str]) -> Report:
    """
    Read the meta and stats files of a run.

    :param Path folder: The `mutants/` folder.
    :param Sequence[str] files: The module paths of the run; empty for
        every module with timed mutants.
    :returns: The report; empty when the folder is missing.
    :rtype: Report
    """
    mutants = read_mutants(folder, files)
    stats = read_stats(folder)
    modules = module_times(mutants)
    return Report(
        modules=modules,
        total_seconds=sum(m.seconds for m in mutants),
        baseline=stats.baseline,
        tests_per_function=tests_summary(mutants, stats),
        by_kind=seconds_by_kind(mutants),
        slowest=tuple(
            sorted(mutants, key=seconds_of, reverse=True)[:TOP_COUNT]
        ),
        missing=missing_files(folder, files),
    )


def missing_files(folder: Path, files: Sequence[str]) -> tuple[str, ...]:
    """
    List the named files that have no meta file.

    :param Path folder: The `mutants/` folder.
    :param Sequence[str] files: The module paths named by the user.
    :returns: The names with no meta file, in the order given.
    :rtype: tuple[str, ...]
    """
    return tuple(
        name
        for name in files
        if not (folder / f"{name}{META_SUFFIX}").is_file()
    )


def read_mutants(folder: Path, files: Sequence[str]) -> list[Mutant]:
    """
    Read every mutant that has run, from all meta files.

    :param Path folder: The `mutants/` folder.
    :param Sequence[str] files: The module paths to keep; empty keeps all.
    :returns: The mutants with a duration and an exit code.
    :rtype: list[Mutant]
    """
    mutants: list[Mutant] = []
    for path in sorted(folder.rglob(f"*{META_SUFFIX}")):
        name = path.relative_to(folder).as_posix().removesuffix(META_SUFFIX)
        if not files or name in files:
            mutants.extend(read_meta(path, name))
    return mutants


def read_meta(path: Path, name: str) -> list[Mutant]:
    """
    Read the mutants of one meta file.

    :param Path path: The meta file.
    :param str name: The module path.
    :returns: The mutants that ran; empty when the file is half written.
    :rtype: list[Mutant]
    """
    data = read_json(path)
    codes = data.get("exit_code_by_key")
    durations = data.get("durations_by_key")
    if not isinstance(codes, dict) or not isinstance(durations, dict):
        return []
    mutants = []
    for key, seconds in durations.items():
        code = codes.get(key)
        if is_number(seconds) and is_timed(code):
            mutants.append(Mutant(key, name, float(seconds), kind_of(code)))
    return mutants


def is_timed(code: object) -> bool:
    """
    Tell whether an exit code belongs to a mutant that finished.

    :param object code: The value in `exit_code_by_key`.
    :returns: False for a pending code (None, 2), as `mutate_status`
        does, and for a value that is not an integer (a string or a
        bool is not a code).
    :rtype: bool
    """
    if isinstance(code, bool) or not isinstance(code, int):
        return False
    return kind_of(code) != "pending"


def is_number(value: object) -> bool:
    """
    Tell whether a JSON value is a number.

    :param object value: The value.
    :returns: True for an int or a float, not for a bool.
    :rtype: bool
    """
    return isinstance(value, int | float) and not isinstance(value, bool)


def read_json(path: Path) -> dict[str, object]:
    """
    Read a JSON object from a file.

    :param Path path: The file.
    :returns: The object; empty when the file is missing, not valid JSON
        (mutmut may be writing it) or not an object.
    :rtype: dict[str, object]
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def kind_of(code: int | None) -> str:
    """
    Name the kind of a mutant from its exit code, as mutmut does.

    :param int | None code: The exit code.
    :returns: The kind of `mutmut_codes.classify`.
    :rtype: str
    """
    return classify(code)


def read_stats(folder: Path) -> Stats:
    """
    Read the stats phase file.

    :param Path folder: The `mutants/` folder.
    :returns: The baseline seconds and the covering tests per function;
        None for what the file does not hold.
    :rtype: Stats
    """
    data = read_json(folder / STATS_NAME)
    seconds = data.get("stats_time")
    baseline = float(seconds) if is_number(seconds) else None
    covering = data.get("tests_by_mangled_function_name")
    if not isinstance(covering, dict):
        return Stats(baseline, None)
    return Stats(baseline, {f: len(t) for f, t in covering.items()})


def module_times(mutants: Sequence[Mutant]) -> tuple[ModuleTimes, ...]:
    """
    Group mutants by module.

    :param Sequence[Mutant] mutants: The mutants that ran.
    :returns: One entry per module, in name order.
    :rtype: tuple[ModuleTimes, ...]
    """
    by_module: dict[str, list[Mutant]] = {}
    for mutant in mutants:
        by_module.setdefault(mutant.module, []).append(mutant)
    return tuple(
        ModuleTimes(
            name=name,
            mutants=len(group),
            seconds=sum(m.seconds for m in group),
            slowest=max(group, key=seconds_of),
        )
        for name, group in sorted(by_module.items())
    )


def seconds_of(mutant: Mutant) -> float:
    """
    Give the sort key of a mutant.

    :param Mutant mutant: A mutant.
    :returns: Its seconds.
    :rtype: float
    """
    return mutant.seconds


def tests_summary(
    mutants: Sequence[Mutant], stats: Stats
) -> tuple[int, float, int] | None:
    """
    Summarise how many tests cover each mutated function.

    :param Sequence[Mutant] mutants: The mutants that ran.
    :param Stats stats: The stats file contents.
    :returns: Min, median and max, or None when the stats file has no
        test list or no mutant ran. A function the file does not list
        counts as 0 tests.
    :rtype: tuple[int, float, int] | None
    """
    if stats.tests is None or not mutants:
        return None
    functions = {m.function for m in mutants}
    counts = [stats.tests.get(function, 0) for function in functions]
    return min(counts), statistics.median(counts), max(counts)


def seconds_by_kind(mutants: Sequence[Mutant]) -> dict[str, float]:
    """
    Add up the seconds per result kind.

    :param Sequence[Mutant] mutants: The mutants that ran.
    :returns: Seconds for killed, survived and timed out mutants; kinds
        with no mutant are left out.
    :rtype: dict[str, float]
    """
    counted = frozenset({"killed", "survived", "timeout"})
    totals: dict[str, float] = {}
    for mutant in mutants:
        if mutant.kind in counted:
            totals[mutant.kind] = totals.get(mutant.kind, 0.0) + mutant.seconds
    return totals


def format_report(report: Report) -> str:
    """
    Describe a report in a few lines.

    :param Report report: The report.
    :returns: Module rows, the run lines and the slowest mutants.
    :rtype: str
    """
    missing = "no meta file for: " + ", ".join(report.missing)
    if not report.modules:
        return missing if report.missing else "no timed mutants found yet"
    lines = [module_line(module) for module in report.modules]
    lines.append("")
    lines.extend(run_lines(report))
    lines.append("")
    lines.append(f"slowest mutants (top {TOP_COUNT})")
    for rank, mutant in enumerate(report.slowest, start=1):
        lines.append(f"{rank}. {mutant.seconds:.2f}s {mutant.key}")
    if report.missing:
        lines.extend(["", missing])
    return "\n".join(lines)


def module_line(module: ModuleTimes) -> str:
    """
    Write the numbers of one module.

    :param ModuleTimes module: The module.
    :returns: A line with the mutants, total, mean and slowest mutant.
    :rtype: str
    """
    slowest = module.slowest
    return (
        f"{module.name}: {module.mutants} mutants, {module.seconds:.1f}s, "
        f"{module.mean:.3f}s per mutant, "
        f"slowest {slowest.key} {slowest.seconds:.2f}s"
    )


def run_lines(report: Report) -> list[str]:
    """
    Write the lines about the whole run.

    :param Report report: The report.
    :returns: Mutant seconds with the baseline, the tests per function
        and the time per result kind.
    :rtype: list[str]
    """
    baseline = "unknown"
    if report.baseline is not None:
        baseline = f"{report.baseline:.1f}s"
    lines = [
        f"mutant seconds {report.total_seconds:.1f}s, stats phase {baseline}"
    ]
    if report.tests_per_function is None:
        lines.append("tests per mutated function: unknown")
    else:
        low, middle, high = report.tests_per_function
        lines.append(
            f"tests per mutated function: min {low}, "
            f"median {middle:g}, max {high}"
        )
    lines.append(kinds_line(report))
    return lines


def kinds_line(report: Report) -> str:
    """
    Write the share of time per result kind.

    :param Report report: The report.
    :returns: A line such as `time by result: killed 5.0s (50%), ...`.
    :rtype: str
    """
    parts = []
    labels = (
        ("killed", "killed"),
        ("survived", "survived"),
        ("timeout", "timed out"),
    )
    for kind, label in labels:
        seconds = report.by_kind.get(kind, 0.0)
        share = 0
        if report.total_seconds > 0:
            share = round(100 * seconds / report.total_seconds)
        parts.append(f"{label} {seconds:.1f}s ({share}%)")
    return "time by result: " + ", ".join(parts)


def append_csv(path: Path, today: str, report: Report) -> None:
    """
    Append one row per module to a CSV file.

    :param Path path: The CSV file; created with a header when new or
        empty. Its parent folder is created too.
    :param str today: The run date.
    :param Report report: The report.
    :returns: None.
    :rtype: None
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ("date", "module", "mutants", "seconds")
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(header)
        for module in report.modules:
            writer.writerow(
                [today, module.name, module.mutants, f"{module.seconds:.3f}"]
            )


def real_environment() -> Environment:
    """
    Build the environment of a real run.

    :returns: The output and the date of this machine.
    :rtype: Environment
    """
    return Environment(say=print, today=lambda: date.today().isoformat())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_environment()))
