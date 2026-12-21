"""Time the developer's tools and append the rows to `perf.csv`.

Standard library only. It times `make check` step by step, `make mutate`
of one fixed module and the CI jobs, and writes rows with `group=tooling`
in the same CSV as `crisol perf` (the header is the schema, append only).

Run it with `make perf-tooling ARGS="check"` (also `mutate`, `tests`,
`ci` or `all`). It says how long a run takes and asks first. The file is
`$CRISOL_PERF_DIR/perf.csv`, by default
`~/.local/share/crisol/perf/perf.csv`. The subprocess runner and the
clock are injected, so the tests never start `make` or read real time.
"""

import argparse
import csv
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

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
CHECK_CAP_S = 600
NICE = ("nice", "-n", "19")
REQUIRED_TOOLS = ("make", "uv")
MUTATE_FILE = "src/crisol/domain/perf.py"
MUTATE_CAP_S = 600
TIMEOUT_CODE = 124
TESTS_CAP_S = 600
TESTS_COMMAND = (
    *NICE,
    "uv",
    "run",
    "pytest",
    "-m",
    "not slow",
    "--durations=20",
    "-q",
)
SUITE_LABEL = "fast"
TARGETS = ("check", "mutate", "tests", "ci")
SLOW_TARGETS = ("check", "mutate", "tests")
CI_RUNS = 20
PERF_DIR_VARIABLE = "CRISOL_PERF_DIR"
DEFAULT_PERF_DIR = "~/.local/share/crisol/perf"
CPUINFO = Path("/proc/cpuinfo")
MEMINFO = Path("/proc/meminfo")
GPU_QUERY = (
    "nvidia-smi",
    "--query-gpu=name,memory.total,driver_version",
    "--format=csv,noheader,nounits",
)
DURATION_LINE = re.compile(
    r"^(?P<seconds>\d+(?:\.\d+)?)s\s+(?P<phase>call|setup|teardown)\s+"
    r"(?P<test_id>\S.*)$"
)
SUMMARY_LINE = re.compile(
    r"(?:(?P<passed>\d+) passed.*)? in (?P<seconds>\d+(?:\.\d+)?)s"
)
LENGTHS = {
    "check": (
        f"3 runs of `make check`, each niced and capped at "
        f"{CHECK_CAP_S // 60} min (3 to 30 minutes)"
    ),
    "mutate": f"one run of {MUTATE_FILE}, capped at {MUTATE_CAP_S // 60} min",
    "tests": (
        "one run of the fast tests with durations, niced, capped at "
        f"{TESTS_CAP_S // 60} min"
    ),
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


def default_csv(environ: Mapping[str, str]) -> Path:
    """
    Name the CSV file, the same folder `crisol perf` uses.

    :param Mapping[str, str] environ: The environment variables.
    :returns: `perf.csv` in `CRISOL_PERF_DIR`, or in the default folder.
    :rtype: Path
    """
    folder = environ.get(PERF_DIR_VARIABLE) or DEFAULT_PERF_DIR
    return Path(folder).expanduser() / "perf.csv"


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """
    Read the command line.

    :param Sequence[str] argv: Command-line arguments.
    :returns: The parsed arguments.
    :rtype: argparse.Namespace
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=(*TARGETS, "all"), nargs="?")
    parser.add_argument("--csv", type=Path, default=default_csv(os.environ))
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
    if "tests" in targets:
        rows.extend(time_tests(env.runner))
    if "ci" in targets and env.which("gh") is not None:
        rows.extend(time_ci(env.runner))
    return rows


def time_check(runner: Runner, clock: Clock) -> list[dict[str, str]]:
    """
    Time every `make check` step three times, plus the total of each run.

    Each run is niced and has a ten-minute budget shared by its steps; a
    step cut by the budget is `partial` and the rest of that run is skipped.

    :param Runner runner: Runs a command.
    :param Clock clock: Returns seconds.
    :returns: One row per step that ran and one for the total.
    :rtype: list[dict[str, str]]
    """
    seconds: dict[str, list[float]] = {step: [] for step in CHECK_STEPS}
    codes: dict[str, int] = {}
    totals: list[float] = []
    for _ in range(CHECK_RUNS):
        totals.append(run_check_once(runner, clock, seconds, codes))
    rows = [
        check_row(step, seconds[step], codes)
        for step in CHECK_STEPS
        if seconds[step]
    ]
    failed = bool(codes)
    total = summary_row("tooling.check.total", totals, failed)
    if TIMEOUT_CODE in codes.values():
        total["status"] = "partial"
        total["note"] = f"cut by the {CHECK_CAP_S} s cap"
    rows.append(total)
    return rows


def run_check_once(
    runner: Runner,
    clock: Clock,
    seconds: dict[str, list[float]],
    codes: dict[str, int],
) -> float:
    """
    Run the four steps once inside the budget of one run.

    :param Runner runner: Runs a command.
    :param Clock clock: Returns seconds.
    :param dict seconds: Step to timings, updated in place.
    :param dict codes: Step to the last non-zero exit code, updated.
    :returns: The seconds the run took.
    :rtype: float
    """
    spent = 0.0
    for step in CHECK_STEPS:
        command = (*NICE, "make", step)
        elapsed, code = timed(runner, clock, command, CHECK_CAP_S - spent)
        seconds[step].append(elapsed)
        spent += elapsed
        if code != 0:
            codes[step] = code
        if code == TIMEOUT_CODE:
            break
    return spent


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


def time_tests(runner: Runner) -> list[dict[str, str]]:
    """
    Run the fast tests once and take the suite time and the slowest tests.

    The rows, names and status rule are those of `probe_durations` in
    `crisol.application.perf.profile`. The suite time is the one pytest
    prints, so no clock is needed.

    :param Runner runner: Runs a command.
    :returns: The suite row, then one row per slow test; one failed row
        when the output has no summary line.
    :rtype: list[dict[str, str]]
    """
    result = runner(TESTS_COMMAND, TESTS_CAP_S)
    name = f"tooling.suite.{SUITE_LABEL}"
    try:
        tests, total, passed = parse_durations(result.stdout)
    except ValueError as error:
        return [single_row(name, 0.0, "failed", str(error))]
    if result.returncode == 0:
        status, note = "ok", f"{passed} passed"
    else:
        status, note = "partial", f"exit code {result.returncode}"
    rows = [single_row(name, total, status, note)]
    for seconds, phase, test_id in tests:
        test_name = f"tooling.test.{phase}.{test_id}"
        rows.append(single_row(test_name, seconds, status, ""))
    return rows


def single_row(
    probe: str, seconds: float, status: str, note: str
) -> dict[str, str]:
    """
    Build the row of one measured run (n is 1).

    :param str probe: The probe name.
    :param float seconds: The measured time.
    :param str status: One of the summary statuses.
    :param str note: Free text.
    :returns: The row, with numbers as text.
    :rtype: dict[str, str]
    """
    row = summary_row(probe, [seconds], False, note)
    row["status"] = status
    return row


def parse_durations(
    text: str,
) -> tuple[list[tuple[float, str, str]], float, int]:
    """
    Parse the text of `pytest --durations=N`, as the package does.

    :param str text: The standard output of pytest.
    :returns: The slow tests as (seconds, phase, test id), the suite
        seconds and the number passed.
    :rtype: tuple[list[tuple[float, str, str]], float, int]
    :raises ValueError: If there is no summary line.
    """
    lines = text.splitlines()
    matches = [DURATION_LINE.match(line.strip()) for line in lines]
    tests = [
        (float(m["seconds"]), m["phase"], m["test_id"].strip())
        for m in matches
        if m is not None
    ]
    for line in reversed(lines):
        found = SUMMARY_LINE.search(line.strip("= "))
        if found and not DURATION_LINE.match(line.strip()):
            passed = int(found["passed"] or 0)
            return tests, float(found["seconds"]), passed
    raise ValueError("no pytest summary line found")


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
    probe = f"tooling.check.{step}"
    if step not in failures:
        return summary_row(probe, seconds, False)
    if failures[step] == TIMEOUT_CODE:
        row = summary_row(probe, seconds, True)
        row["status"] = "partial"
        row["note"] = f"cut by the {CHECK_CAP_S} s cap"
        return row
    return summary_row(probe, seconds, True, f"exit {failures[step]}")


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
    sha = env.runner(("git", "rev-parse", "HEAD"), None)
    stamp = {
        "timestamp": env.now(),
        "git_sha": sha.stdout.strip(),
        "crisol_version": env.version,
        "machine": env.machine,
    }
    return [{**stamp, **row} for row in rows]


def append_rows(
    path: Path,
    rows: list[dict[str, str]],
    known: Sequence[str] = COLUMNS,
) -> None:
    """
    Append rows to the CSV, creating it or upgrading an older header.

    The file is replaced in one step (a temp file in the same folder, then
    `os.replace`), so a failure leaves the old file whole. Columns this
    script does not know are kept, after the known ones.

    :param Path path: The CSV file.
    :param list rows: The rows; a missing column is written empty.
    :param Sequence[str] known: The schema columns; `design_metrics.py`
        passes its own.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    kept, extras = upgraded_rows(path, known)
    columns = (*known, *extras)
    with tempfile.NamedTemporaryFile(
        "w", newline="", dir=path.parent, prefix=".perf-", delete=False
    ) as handle:
        try:
            write_csv(handle, columns, [*kept, *rows])
            handle.flush()
            Path(handle.name).replace(path)
        except BaseException:
            Path(handle.name).unlink(missing_ok=True)
            raise


def write_csv(
    handle: TextIO, columns: Sequence[str], rows: list[dict[str, str]]
) -> None:
    """
    Write the header and the rows.

    :param TextIO handle: The open text file.
    :param Sequence[str] columns: The header.
    :param list rows: The rows; a missing column is written empty.
    :returns: Nothing.
    :rtype: None
    """
    writer = csv.DictWriter(handle, fieldnames=list(columns), restval="")
    writer.writeheader()
    writer.writerows(rows)


def upgraded_rows(
    path: Path, known: Sequence[str] = COLUMNS
) -> tuple[list[dict[str, str]], list[str]]:
    """
    Read the rows already in the file, by column name.

    :param Path path: The CSV file, which may not exist.
    :param Sequence[str] known: The schema columns.
    :returns: The existing rows and the names of the columns that are not
        in `known`, in file order.
    :rtype: tuple[list[dict[str, str]], list[str]]
    """
    if not path.exists():
        return [], []
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
        names = reader.fieldnames or ()
    return rows, [name for name in names if name not in known]


def subprocess_runner(
    command: Sequence[str], timeout: float | None
) -> RunResult:
    """
    Run a command for real, as the script does outside tests.

    The command starts in its own session; on a timeout the whole process
    group is killed, so grandchildren (mutmut workers) stop too.

    :param Sequence[str] command: The command line.
    :param float | None timeout: The cap in seconds, or None.
    :returns: The exit code (124 on a timeout, as `timeout(1)`) and output.
    :rtype: RunResult
    """
    with subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as process:
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return RunResult(TIMEOUT_CODE, "")
    return RunResult(process.returncode, output)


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
        now=lambda: datetime.now().astimezone().isoformat(timespec="seconds"),
        version=version,
        machine=read_machine(),
    )


def read_machine() -> str:
    """
    Describe this machine in the text `crisol perf` writes.

    :returns: The machine text; unknown facts are left out.
    :rtype: str
    """
    cpu = parse_cpu_name(read_text(CPUINFO))
    ram_mb = parse_ram_mb(read_text(MEMINFO))
    return machine_text(cpu, ram_mb, read_gpu_line())


def machine_text(cpu: str, ram_mb: int, gpu_line: str) -> str:
    """
    Join the facts as `describe_machine` in the package does.

    :param str cpu: The processor name, empty when unknown.
    :param int ram_mb: Total RAM in MiB, 0 when unknown.
    :param str gpu_line: `name, vram MiB, driver` of the first GPU, or an
        empty text when there is none.
    :returns: The facts joined by `; `, ending in `no GPU` when there is
        no GPU.
    :rtype: str
    """
    facts = [cpu] if cpu else []
    if ram_mb:
        facts.append(f"{ram_mb} MiB RAM")
    parts = [part.strip() for part in gpu_line.split(",")]
    if len(parts) != 3:
        facts.append("no GPU")
        return "; ".join(facts)
    name, vram, driver = parts
    facts.append(f"{name}, {vram} MiB")
    if driver:
        facts.append(f"driver {driver}")
    return "; ".join(facts)


def read_text(path: Path) -> str:
    """
    Read a text file, or give an empty text.

    :param Path path: The file.
    :returns: Its text, or an empty text when it cannot be read.
    :rtype: str
    """
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def parse_cpu_name(text: str) -> str:
    """
    Find the first `model name` line of a `/proc/cpuinfo` text.

    :param str text: The text.
    :returns: The name, or an empty text when there is none.
    :rtype: str
    """
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "model name":
            return value.strip()
    return ""


def parse_ram_mb(text: str) -> int:
    """
    Read `MemTotal` of a `/proc/meminfo` text.

    :param str text: The text.
    :returns: Total RAM in MiB, 0 when there is no such line.
    :rtype: int
    """
    found = re.search(r"^MemTotal:\s+(\d+) kB", text, re.MULTILINE)
    return int(found[1]) // 1024 if found else 0


def read_gpu_line() -> str:
    """
    Ask `nvidia-smi` for the first GPU, when the tool exists.

    :returns: `name, vram MiB, driver`, or an empty text.
    :rtype: str
    """
    if shutil.which(GPU_QUERY[0]) is None:
        return ""
    try:
        result = subprocess_runner(GPU_QUERY, 10)
    except OSError:
        return ""
    lines = result.stdout.splitlines()
    return lines[0] if result.returncode == 0 and lines else ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_environment()))
