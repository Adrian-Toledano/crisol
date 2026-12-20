"""Time the developer's tools and append the rows to `perf.csv`.

Standard library only. It times `make check` step by step, `make mutate`
of one fixed module and the CI jobs, and writes rows with `group=tooling`
in the same CSV as `crisol perf` (the header is the schema, append only).

Run it with `make perf-tooling ARGS="check"`. It says how long a run takes
and asks first. The subprocess runner and the clock are injected, so the
tests never start `make` or read real time.
"""

import argparse
import csv
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

COLUMNS = (
    "timestamp",
    "git_sha",
    "crisol_version",
    "machine",
    "llama_swap_build",
    "group",
    "probe",
    "n",
    "warmup",
    "min_s",
    "median_s",
    "max_s",
    "rss_peak_mb",
    "vram_mb",
    "status",
    "note",
)
CHECK_STEPS = ("lint", "typecheck", "imports", "test")
CHECK_RUNS = 3
REQUIRED_TOOLS = ("make", "uv")
MUTATE_FILE = "src/crisol/domain/perf.py"
MUTATE_CAP_S = 600
TIMEOUT_CODE = 124
TARGETS = ("check", "mutate", "ci")
SLOW_TARGETS = ("check", "mutate")
CI_RUNS = 20
DEFAULT_CSV = Path.home() / ".local/share/crisol/perf/perf.csv"
LENGTHS = {
    "check": "about 3 x the time of one `make check` (3 to 10 minutes)",
    "mutate": f"one run of {MUTATE_FILE}, capped at {MUTATE_CAP_S // 60} min",
    "ci": "a few seconds, read only",
}


@dataclass(frozen=True, slots=True)
class RunResult:
    """
    The outcome of one subprocess.

    :ivar int returncode: The exit code.
    :ivar str stdout: The standard output text.
    """

    returncode: int
    stdout: str


Runner = Callable[[Sequence[str], float | None], RunResult]
Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class Environment:
    """
    Everything the script takes from the outside, so tests can replace it.

    :ivar Runner runner: Runs a command with an optional timeout.
    :ivar Clock clock: Returns seconds, monotonic.
    :ivar Callable ask: Shows a prompt and returns the typed answer.
    :ivar Callable which: Finds a tool on the path, or None.
    :ivar Callable say: Prints one line.
    :ivar Callable now: Returns the ISO timestamp to write in the rows.
    :ivar str version: The Crisol version to write in the rows.
    :ivar str machine: A short description of this machine.
    """

    runner: Runner
    clock: Clock
    ask: Callable[[str], str]
    which: Callable[[str], str | None]
    say: Callable[[str], None]
    now: Callable[[], str]
    version: str
    machine: str


def main(argv: Sequence[str], env: Environment) -> int:
    """
    Run the script.

    :param Sequence[str] argv: Command-line arguments.
    :param Environment env: The injected outside world.
    :returns: 0 on success, 1 when the user said no, 2 on a missing tool.
    :rtype: int
    """
    args = parse_args(argv)
    targets = TARGETS if args.target == "all" else (args.target,)
    if missing_tools(targets, env):
        return 2
    if not confirmed(targets, args.yes, env):
        env.say("Nothing was run.")
        return 1
    rows = collect_rows(targets, env)
    append_rows(args.csv, stamp_rows(rows, env))
    env.say(f"Wrote {len(rows)} rows to {args.csv}.")
    return 0


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The parsed arguments.
    :rtype: argparse.Namespace
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=(*TARGETS, "all"), nargs="?")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--yes", action="store_true", help="do not ask")
    parsed = parser.parse_args(list(argv))
    if parsed.target is None:
        parser.error("choose a target: " + ", ".join((*TARGETS, "all")))
    return parsed


def missing_tools(targets: Sequence[str], env: Environment) -> list[str]:
    """
    Check `make`, `uv` and `gh` and say which are missing.

    `make` and `uv` are required; without `gh` the CI times are skipped.

    :param Sequence[str] targets: What will run.
    :param Environment env: The injected outside world.
    :returns: The names of the required tools that were not found.
    :rtype: list[str]
    """
    missing = [t for t in REQUIRED_TOOLS if env.which(t) is None]
    if missing:
        env.say("Missing tools: " + ", ".join(missing))
    if "ci" in targets and env.which("gh") is None:
        env.say("gh not found: the CI times are skipped.")
    return missing


def confirmed(
    targets: Sequence[str], assume_yes: bool, env: Environment
) -> bool:
    """
    Say how long the run takes and ask before it starts.

    :param Sequence[str] targets: What will run.
    :param bool assume_yes: True to skip the question. The read-only `ci`
        target never asks.
    :param Environment env: The injected outside world.
    :returns: True when the run may start.
    :rtype: bool
    """
    for target in targets:
        env.say(f"{target}: {LENGTHS[target]}")
    if assume_yes or not set(targets) & set(SLOW_TARGETS):
        return True
    answer = env.ask("Start? [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def collect_rows(
    targets: Sequence[str], env: Environment
) -> list[dict[str, str]]:
    """
    Run each target and gather its rows.

    :param Sequence[str] targets: What to run.
    :param Environment env: The injected outside world.
    :returns: The rows, without the stamp columns.
    :rtype: list[dict[str, str]]
    """
    rows: list[dict[str, str]] = []
    if "check" in targets:
        rows.extend(time_check(env.runner, env.clock))
    if "mutate" in targets:
        rows.extend(time_mutate(env.runner, env.clock))
    if "ci" in targets and env.which("gh") is not None:
        rows.extend(time_ci(env.runner))
    return rows


def time_check(runner: Runner, clock: Clock) -> list[dict[str, str]]:
    """
    Time every `make check` step three times, plus the total of each run.

    :param Runner runner: Runs a command.
    :param Clock clock: Returns seconds.
    :returns: One row per step and one for the total.
    :rtype: list[dict[str, str]]
    """
    seconds: dict[str, list[float]] = {step: [] for step in CHECK_STEPS}
    failures: dict[str, int] = {}
    for _ in range(CHECK_RUNS):
        for step in CHECK_STEPS:
            elapsed, code = timed(runner, clock, ("make", step), None)
            seconds[step].append(elapsed)
            if code != 0:
                failures[step] = code
    rows = [check_row(step, seconds[step], failures) for step in CHECK_STEPS]
    totals = [sum(run) for run in zip(*seconds.values(), strict=True)]
    rows.append(summary_row("tooling.check.total", totals, bool(failures)))
    return rows


def time_mutate(runner: Runner, clock: Clock) -> list[dict[str, str]]:
    """
    Time `make mutate` of the fixed module once, at the lowest priority.

    One run only: the cap is ten minutes and a repeat would not fit a
    sitting. A run cut by the cap is `partial`.

    :param Runner runner: Runs a command.
    :param Clock clock: Returns seconds.
    :returns: One row.
    :rtype: list[dict[str, str]]
    """
    command = ("nice", "-n", "19", "make", "mutate", f"FILES={MUTATE_FILE}")
    elapsed, code = timed(runner, clock, command, MUTATE_CAP_S)
    stem = Path(MUTATE_FILE).stem
    row = summary_row(f"tooling.mutate.{stem}", [elapsed], code != 0)
    if code == TIMEOUT_CODE:
        row["status"] = "partial"
        row["note"] = f"cut by the {MUTATE_CAP_S} s cap"
    elif code != 0:
        row["note"] = f"exit {code}"
    return [row]


def time_ci(runner: Runner) -> list[dict[str, str]]:
    """
    Read the job times of the last 20 runs on `main`, read only.

    `gh run list` has no job data, so the successful runs are opened with
    `gh run view --json jobs`. Failed, unfinished or unreadable data give
    fewer rows, never an error.

    :param Runner runner: Runs a command.
    :returns: One row per job name, over the successful runs.
    :rtype: list[dict[str, str]]
    """
    listing = gh_json(
        runner,
        (
            "gh run list --branch main"
            f" --limit {CI_RUNS} --json databaseId,conclusion"
        ).split(),
    )
    seconds: dict[str, list[float]] = {}
    for run in listing if isinstance(listing, list) else []:
        if run.get("conclusion") == "success":
            add_job_times(runner, run["databaseId"], seconds)
    return [
        summary_row(f"tooling.ci.{name}", values, False)
        for name, values in seconds.items()
    ]


def add_job_times(
    runner: Runner, run_id: int, seconds: dict[str, list[float]]
) -> None:
    """
    Add the duration of each finished, successful job of one run.

    :param Runner runner: Runs a command.
    :param int run_id: The run id.
    :param dict seconds: Job name to durations, updated in place.
    :returns: Nothing.
    :rtype: None
    """
    command = ["gh", "run", "view", str(run_id), "--json", "jobs"]
    data = gh_json(runner, command)
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    for job in jobs:
        if job.get("conclusion") == "success" and job.get("completedAt"):
            start = datetime.fromisoformat(job["startedAt"])
            end = datetime.fromisoformat(job["completedAt"])
            seconds.setdefault(job["name"], []).append(
                (end - start).total_seconds()
            )


def gh_json(runner: Runner, command: Sequence[str]) -> Any:
    """
    Run a `gh` command and parse its JSON output.

    :param Runner runner: Runs a command.
    :param Sequence[str] command: The `gh` command line.
    :returns: The parsed JSON, or None when the call or the parse failed.
    :rtype: Any
    """
    result = runner(command, None)
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def check_row(
    step: str, seconds: list[float], failures: dict[str, int]
) -> dict[str, str]:
    """
    Build the row of one `make check` step.

    :param str step: The make target.
    :param list seconds: The three timings.
    :param dict failures: Step to the last non-zero exit code.
    :returns: The row.
    :rtype: dict[str, str]
    """
    if step not in failures:
        return summary_row(f"tooling.check.{step}", seconds, False)
    note = f"exit {failures[step]}"
    return summary_row(f"tooling.check.{step}", seconds, True, note)


def timed(
    runner: Runner,
    clock: Clock,
    command: Sequence[str],
    timeout: float | None,
) -> tuple[float, int]:
    """
    Run one command and measure its wall time.

    :param Runner runner: Runs a command.
    :param Clock clock: Returns seconds.
    :param Sequence[str] command: The command line.
    :param float | None timeout: The cap in seconds, or None.
    :returns: The elapsed seconds and the exit code.
    :rtype: tuple[float, int]
    """
    start = clock()
    result = runner(command, timeout)
    return clock() - start, result.returncode


def summary_row(
    probe: str, seconds: list[float], failed: bool, note: str = ""
) -> dict[str, str]:
    """
    Build a `PerfSummary`-shaped row from repeated timings.

    :param str probe: The probe name.
    :param list seconds: The timings, at least one.
    :param bool failed: True when a run exited non-zero.
    :param str note: Free text.
    :returns: The row, with numbers as text.
    :rtype: dict[str, str]
    """
    return {
        "group": "tooling",
        "probe": probe,
        "n": str(len(seconds)),
        "warmup": "0",
        "min_s": f"{min(seconds):.3f}",
        "median_s": f"{statistics.median(seconds):.3f}",
        "max_s": f"{max(seconds):.3f}",
        "status": "failed" if failed else "ok",
        "note": note,
    }


def stamp_rows(
    rows: list[dict[str, str]], env: Environment
) -> list[dict[str, str]]:
    """
    Add the timestamp, commit, version and machine to every row.

    :param list rows: The rows from the probes.
    :param Environment env: The injected outside world.
    :returns: New rows with the stamp columns filled.
    :rtype: list[dict[str, str]]
    """
    sha = env.runner(("git", "rev-parse", "--short", "HEAD"), None)
    stamp = {
        "timestamp": env.now(),
        "git_sha": sha.stdout.strip(),
        "crisol_version": env.version,
        "machine": env.machine,
    }
    return [{**stamp, **row} for row in rows]


def append_rows(path: Path, rows: list[dict[str, str]]) -> None:
    """
    Append rows to the CSV, creating it or upgrading an older header.

    :param Path path: The CSV file.
    :param list rows: The rows; a missing column is written empty.
    :returns: Nothing.
    :rtype: None
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = upgraded_rows(path)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, restval="")
        writer.writeheader()
        writer.writerows([*kept, *rows])


def upgraded_rows(path: Path) -> list[dict[str, str]]:
    """
    Read the rows already in the file, by column name.

    :param Path path: The CSV file, which may not exist.
    :returns: The existing rows; columns not in the file read as empty.
    :rtype: list[dict[str, str]]
    """
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return [
            {key: value for key, value in row.items() if key in COLUMNS}
            for row in csv.DictReader(handle)
        ]


def subprocess_runner(
    command: Sequence[str], timeout: float | None
) -> RunResult:
    """
    Run a command for real, as the script does outside tests.

    :param Sequence[str] command: The command line.
    :param float | None timeout: The cap in seconds, or None.
    :returns: The exit code (124 on a timeout, as `timeout(1)`) and output.
    :rtype: RunResult
    """
    try:
        done = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return RunResult(TIMEOUT_CODE, "")
    return RunResult(done.returncode, done.stdout)


def real_environment() -> Environment:
    """
    Build the environment of a real run.

    :returns: The runner, clock, prompt and tools of this machine.
    :rtype: Environment
    """
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as handle:
        version = str(tomllib.load(handle)["project"]["version"])
    return Environment(
        runner=subprocess_runner,
        clock=time.perf_counter,
        ask=input,
        which=shutil.which,
        say=print,
        now=lambda: datetime.now().isoformat(timespec="seconds"),
        version=version,
        machine=f"{platform.machine()}, {os.cpu_count()} cpus",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_environment()))
