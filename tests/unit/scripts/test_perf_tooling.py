"""Tests for `scripts/perf_tooling.py`.

No test starts `make`, `uv` or `gh` and none reads real time: the runner and
the clock are scripted. The script is loaded by path because `scripts/` is
not a package.

The file is ordered constants, functions, then tests.
"""

import ast
import contextlib
import csv
import dataclasses
import importlib.util
import json
import os
import signal
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType

import pytest

from crisol.application.perf.perf_store import describe_machine
from crisol.application.perf.profile import parse_durations
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.perf import PerfSummary

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "perf_tooling.py"
PERF_CSV_SOURCE = ROOT / "src/crisol/application/perf/perf_csv.py"
NICE = ("nice", "-n", "19")
PYTEST_SAMPLE = """\
============ slowest 3 durations ============
2.50s call     tests/unit/test_a.py::test_slow
1.25s setup    tests/unit/test_b.py::test_fixture
0.50s call     tests/unit/test_c.py::test_other
=========== 10 passed, 1 skipped in 12.34s ===========
"""
CHECK_STEPS = ("lint", "typecheck", "imports", "test")
OLD_HEADER = ("timestamp", "git_sha", "group", "probe", "median_s")


def load_script() -> ModuleType:
    """
    Load `scripts/perf_tooling.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    spec = importlib.util.spec_from_file_location("perf_tooling", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["perf_tooling"] = module
    spec.loader.exec_module(module)
    return module


tooling = load_script()


class FakeRunner:
    """
    A scripted subprocess runner that records every call.

    :ivar list calls: The `(command, timeout)` pairs received.
    :ivar dict replies: Command prefix to reply, looked up by joined text.
    """

    def __init__(self, replies: dict[str, object] | None = None) -> None:
        """
        Build the runner.

        :param dict replies: Joined command to a `RunResult`.
        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[tuple[str, ...], float | None]] = []
        self.replies = replies or {}

    def __call__(
        self, command: Sequence[str], timeout: float | None
    ) -> object:
        """
        Record the call and answer it.

        :param Sequence[str] command: The command line.
        :param float | None timeout: The cap in seconds.
        :returns: The scripted reply, or a success with no output.
        :rtype: object
        """
        self.calls.append((tuple(command), timeout))
        joined = " ".join(command)
        return self.replies.get(joined, tooling.RunResult(0, ""))


def scripted_clock(durations: Sequence[float]) -> Callable[[], float]:
    """
    Build a clock whose consecutive reads differ by the given durations.

    Each timed call reads the clock twice, so call `i` lasts
    `durations[i]`.

    :param Sequence[float] durations: Seconds of each timed call, in order.
    :returns: A clock to inject.
    :rtype: Callable[[], float]
    """
    readings: list[float] = []
    now = 100.0
    for duration in durations:
        readings.append(now)
        now += duration
        readings.append(now)
        now += 1000.0
    reads = iter(readings)
    return lambda: next(reads)


def row_for(rows: list[dict[str, str]], probe: str) -> dict[str, str]:
    """
    Find the row of one probe.

    :param list rows: The rows.
    :param str probe: The probe name.
    :returns: The row.
    :rtype: dict[str, str]
    """
    return next(row for row in rows if row["probe"] == probe)


def tooling_mutate_text() -> str:
    """
    Build the joined `make mutate` command the runner is keyed by.

    :returns: The command as one string.
    :rtype: str
    """
    return f"nice -n 19 make mutate FILES={tooling.MUTATE_FILE}"


def run_main(
    argv: list[str],
    runner: FakeRunner,
    answer: str,
    present: Sequence[str] = ("make", "uv", "gh"),
) -> int:
    """
    Run the script's `main` with every dependency injected.

    :param list argv: Command-line arguments.
    :param FakeRunner runner: The scripted runner.
    :param str answer: What the user types at the question.
    :param Sequence[str] present: The tools found on the path.
    :returns: The exit code.
    :rtype: int
    """
    environment = tooling.Environment(
        runner=runner,
        clock=scripted_clock([1] * 12),
        ask=lambda _prompt: answer,
        which=lambda name: name if name in present else None,
        say=lambda _text: None,
        now=lambda: "2026-12-20T10:00:00",
        version="9.9.9",
        machine="test-machine",
    )
    code: int = tooling.main(argv, environment)
    return code


LIST_COMMAND = (
    "gh run list --branch main --limit 20 --json databaseId,conclusion"
)


def job(
    name: str, start: str, end: str | None, ok: bool = True
) -> dict[str, object]:
    """
    Build one job as `gh run view --json jobs` prints it.

    :param str name: The job name.
    :param str start: The start time, ISO with a Z.
    :param str | None end: The end time, or None when unfinished.
    :param bool ok: True for a successful job.
    :returns: The job record.
    :rtype: dict[str, object]
    """
    return {
        "name": name,
        "conclusion": "success" if ok else "failure",
        "startedAt": start,
        "completedAt": end,
    }


def gh_replies() -> dict[str, object]:
    """
    Script `gh` for three runs: two good, one failed.

    Job `check` lasts 60 s and 100 s; `docs` lasts 10 s in run 1 only.

    :returns: Joined command to reply, for `FakeRunner`.
    :rtype: dict[str, object]
    """
    listing = [
        {"databaseId": 1, "conclusion": "success"},
        {"databaseId": 2, "conclusion": "failure"},
        {"databaseId": 3, "conclusion": "success"},
    ]
    run1 = [
        job("check", "2026-12-01T10:00:00Z", "2026-12-01T10:01:00Z"),
        job("docs", "2026-12-01T10:00:00Z", "2026-12-01T10:00:10Z"),
    ]
    run3 = [job("check", "2026-12-03T10:00:00Z", "2026-12-03T10:01:40Z")]
    result = tooling.RunResult
    return {
        LIST_COMMAND: result(0, json.dumps(listing)),
        "gh run view 1 --json jobs": result(0, json.dumps({"jobs": run1})),
        "gh run view 3 --json jobs": result(0, json.dumps({"jobs": run3})),
    }


def wait_until_gone(pid: int) -> bool:
    """
    Poll until no process has the id `pid`, for at most two seconds.

    :param int pid: The process id to watch.
    :returns: True once the process is gone, False when it is still there
        at the deadline.
    :rtype: bool
    """
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


def test_columns_hold_every_summary_field() -> None:
    """
    The CSV header holds each `PerfSummary` field and the plan's extras.

    :returns: Nothing; a pass means the script and the record agree.
    :rtype: None
    """
    fields = {field.name for field in dataclasses.fields(PerfSummary)}
    renamed = {"probe", "group", "n", "warmup", "min_s", "median_s"}
    assert fields <= set(tooling.COLUMNS)
    assert renamed <= set(tooling.COLUMNS)
    extras = ("timestamp", "git_sha", "crisol_version", "machine")
    assert set(extras) <= set(tooling.COLUMNS)
    assert "llama_swap_build" in tooling.COLUMNS


def test_check_times_each_step_three_times() -> None:
    """
    Each step runs three times, in order, and the median is the middle run.

    :returns: Nothing; a pass means 12 `make` calls and hand-made medians.
    :rtype: None
    """
    runner = FakeRunner()
    # run 1: 1,2,3,4  run 2: 5,6,7,8  run 3: 3,4,5,6 -> lint 1,5,3
    durations = [1, 2, 3, 4, 5, 6, 7, 8, 3, 4, 5, 6]
    rows = tooling.time_check(runner, scripted_clock(durations))
    commands = [call[0] for call in runner.calls]
    expected = [(*NICE, "make", step) for step in CHECK_STEPS]
    assert commands[:4] == expected
    assert len(commands) == 12
    lint = row_for(rows, "tooling.check.lint")
    assert (lint["min_s"], lint["median_s"], lint["max_s"]) == (
        "1.000",
        "3.000",
        "5.000",
    )
    assert (lint["n"], lint["warmup"], lint["group"]) == ("3", "0", "tooling")


def test_check_total_sums_the_steps_of_each_run() -> None:
    """
    The total row adds the four steps of each run, then takes the median.

    :returns: Nothing; a pass means totals 10, 26 and 18 give median 18.
    :rtype: None
    """
    durations = [1, 2, 3, 4, 5, 6, 7, 8, 3, 4, 5, 6]
    rows = tooling.time_check(FakeRunner(), scripted_clock(durations))
    total = row_for(rows, "tooling.check.total")
    assert (total["min_s"], total["median_s"], total["max_s"]) == (
        "10.000",
        "18.000",
        "26.000",
    )


def test_check_marks_a_failing_step_failed() -> None:
    """
    A step that exits non-zero gives status `failed` and says so.

    :returns: Nothing; a pass means the failure is not hidden.
    :rtype: None
    """
    runner = FakeRunner({"nice -n 19 make lint": tooling.RunResult(1, "")})
    rows = tooling.time_check(runner, scripted_clock([1] * 12))
    lint = row_for(rows, "tooling.check.lint")
    assert lint["status"] == "failed"
    assert "exit 1" in lint["note"]
    assert row_for(rows, "tooling.check.test")["status"] == "ok"


def test_new_csv_gets_the_header_then_rows(tmp_path: Path) -> None:
    """
    A missing file is created with the header and one line per row.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the header is the schema.
    :rtype: None
    """
    path = tmp_path / "perf" / "perf.csv"
    row = {"probe": "tooling.check.lint", "median_s": "1.000"}
    tooling.append_rows(path, [row])
    with path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert tuple(read[0]) == tuple(tooling.COLUMNS)
    assert read[0]["probe"] == "tooling.check.lint"
    assert read[0]["git_sha"] == ""


def test_old_header_is_upgraded_and_rows_padded(tmp_path: Path) -> None:
    """
    An older header is rewritten to the current one, keeping its rows.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means no row is lost and new ones append.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    path.write_text(",".join(OLD_HEADER) + "\nt0,abc,cli,cli.help,0.5\n")
    tooling.append_rows(path, [{"probe": "tooling.check.lint"}])
    with path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert tuple(read[0]) == tuple(tooling.COLUMNS)
    assert [r["probe"] for r in read] == ["cli.help", "tooling.check.lint"]
    assert read[0]["median_s"] == "0.5"
    assert read[0]["n"] == ""


def test_main_asks_first_and_stops_on_no(tmp_path: Path) -> None:
    """
    Answering no runs nothing and writes nothing.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means no subprocess ran.
    :rtype: None
    """
    runner = FakeRunner()
    csv_path = tmp_path / "perf.csv"
    code = run_main(["check", "--csv", str(csv_path)], runner, "n")
    assert code == 1
    assert runner.calls == []
    assert not csv_path.exists()


def test_main_runs_check_after_yes_and_writes_rows(tmp_path: Path) -> None:
    """
    Answering yes times `make check` and appends rows tagged with the sha.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the rows are in the file.
    :rtype: None
    """
    runner = FakeRunner(
        {"git rev-parse HEAD": tooling.RunResult(0, "abc1234\n")}
    )
    csv_path = tmp_path / "perf.csv"
    code = run_main(["check", "--csv", str(csv_path)], runner, "y")
    assert code == 0
    with csv_path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert len(read) == 5
    assert {r["git_sha"] for r in read} == {"abc1234"}
    assert {r["crisol_version"] for r in read} == {"9.9.9"}


def test_main_reports_missing_tools(tmp_path: Path) -> None:
    """
    A missing `make` stops the run before any question or command.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means exit code 2 and nothing ran.
    :rtype: None
    """
    runner = FakeRunner()
    code = run_main(
        ["check", "--yes", "--csv", str(tmp_path / "p.csv")],
        runner,
        "y",
        present=("uv", "gh"),
    )
    assert code == 2
    assert runner.calls == []


def test_mutate_runs_the_fixed_module_niced_and_capped() -> None:
    """
    `make mutate` runs for the fixed module at lowest priority, with a cap.

    :returns: Nothing; a pass means the command and the 600 s cap are right.
    :rtype: None
    """
    runner = FakeRunner()
    rows = tooling.time_mutate(runner, scripted_clock([42]))
    expected = (
        "nice",
        "-n",
        "19",
        "make",
        "mutate",
        f"FILES={tooling.MUTATE_FILE}",
    )
    assert runner.calls == [(expected, 600)]
    row = row_for(rows, "tooling.mutate.perf")
    assert (row["n"], row["median_s"], row["status"]) == ("1", "42.000", "ok")
    assert row["group"] == "tooling"


def test_mutate_timeout_is_partial_and_says_the_cap() -> None:
    """
    A run cut by the cap is `partial` and the note names the cap.

    :returns: Nothing; a pass means the cut is not read as a full run.
    :rtype: None
    """
    runner = FakeRunner({tooling_mutate_text(): tooling.RunResult(124, "")})
    rows = tooling.time_mutate(runner, scripted_clock([600]))
    row = row_for(rows, "tooling.mutate.perf")
    assert row["status"] == "partial"
    assert "600" in row["note"]


def test_mutate_failure_is_failed() -> None:
    """
    A non-zero exit other than the cap is `failed`.

    :returns: Nothing; a pass means the exit code is in the note.
    :rtype: None
    """
    runner = FakeRunner({tooling_mutate_text(): tooling.RunResult(2, "")})
    rows = tooling.time_mutate(runner, scripted_clock([5]))
    row = row_for(rows, "tooling.mutate.perf")
    assert (row["status"], row["note"]) == ("failed", "exit 2")


def test_main_mutate_says_its_length_and_writes_one_row(
    tmp_path: Path,
) -> None:
    """
    The `mutate` target writes one row after the user agrees.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means one row with the mutate probe.
    :rtype: None
    """
    csv_path = tmp_path / "perf.csv"
    code = run_main(["mutate", "--csv", str(csv_path)], FakeRunner(), "y")
    with csv_path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert code == 0
    assert [r["probe"] for r in read] == ["tooling.mutate.perf"]


def test_ci_gives_one_row_per_job_over_the_successful_runs() -> None:
    """
    Each job gets min, median and max over the runs that succeeded.

    :returns: Nothing; a pass means 60 and 100 s give median 80, and the
        failed run 2 was never opened.
    :rtype: None
    """
    runner = FakeRunner(gh_replies())
    rows = tooling.time_ci(runner)
    check = row_for(rows, "tooling.ci.check")
    assert (check["n"], check["min_s"], check["median_s"]) == (
        "2",
        "60.000",
        "80.000",
    )
    assert check["max_s"] == "100.000"
    assert row_for(rows, "tooling.ci.docs")["n"] == "1"
    opened = [" ".join(call[0]) for call in runner.calls]
    assert "gh run view 2 --json jobs" not in opened


def test_ci_ignores_unfinished_and_failed_jobs() -> None:
    """
    A job with no end time or a failed conclusion is not counted.

    :returns: Nothing; a pass means only the good job is in the row.
    :rtype: None
    """
    listing = [{"databaseId": 1, "conclusion": "success"}]
    jobs = [
        job("check", "2026-12-01T10:00:00Z", "2026-12-01T10:00:30Z"),
        job("check", "2026-12-01T10:00:00Z", None),
        job("check", "2026-12-01T10:00:00Z", "2026-12-01T10:09:00Z", False),
    ]
    result = tooling.RunResult
    runner = FakeRunner(
        {
            LIST_COMMAND: result(0, json.dumps(listing)),
            "gh run view 1 --json jobs": result(0, json.dumps({"jobs": jobs})),
        }
    )
    row = row_for(tooling.time_ci(runner), "tooling.ci.check")
    assert (row["n"], row["median_s"]) == ("1", "30.000")


def test_ci_bad_output_gives_no_rows() -> None:
    """
    A failing or unreadable `gh` gives no rows and no error.

    :returns: Nothing; a pass means the script does not crash.
    :rtype: None
    """
    failing = FakeRunner({LIST_COMMAND: tooling.RunResult(1, "")})
    garbage = FakeRunner({LIST_COMMAND: tooling.RunResult(0, "not json")})
    assert tooling.time_ci(failing) == []
    assert tooling.time_ci(garbage) == []


def test_main_skips_ci_silently_without_gh(tmp_path: Path) -> None:
    """
    Without `gh` the `ci` target calls nothing and exits 0.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means no `gh` call was made.
    :rtype: None
    """
    runner = FakeRunner()
    csv_path = tmp_path / "perf.csv"
    code = run_main(
        ["ci", "--csv", str(csv_path)], runner, "y", present=("make", "uv")
    )
    assert code == 0
    assert all(call[0][0] != "gh" for call in runner.calls)


def test_main_ci_writes_rows_with_gh(tmp_path: Path) -> None:
    """
    With `gh` the `ci` target writes one row per job, with no question.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means two job rows are in the file.
    :rtype: None
    """
    csv_path = tmp_path / "perf.csv"
    code = run_main(
        ["ci", "--csv", str(csv_path)], FakeRunner(gh_replies()), "n"
    )
    with csv_path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert code == 0
    assert sorted(r["probe"] for r in read) == [
        "tooling.ci.check",
        "tooling.ci.docs",
    ]


def test_stamp_writes_the_full_sha() -> None:
    """
    The stamp asks git for the whole commit, as `crisol perf` does.

    :returns: Nothing; a pass means `git rev-parse HEAD` without `--short`.
    :rtype: None
    """
    full = "a" * 40
    runner = FakeRunner({"git rev-parse HEAD": tooling.RunResult(0, full)})
    environment = tooling.Environment(
        runner=runner,
        clock=lambda: 0.0,
        ask=lambda _p: "y",
        which=lambda name: name,
        say=lambda _t: None,
        now=lambda: "t",
        version="1",
        machine="m",
    )
    rows = tooling.stamp_rows([{"probe": "p"}], environment)
    assert rows[0]["git_sha"] == full


def test_runner_kills_the_whole_group_on_timeout(tmp_path: Path) -> None:
    """
    A timeout kills the grandchildren too, not only the child.

    The background `sleep` has its output sent away, so it does not hold
    the runner's pipe: if only the child were killed the runner would
    return at once and the `sleep` would still be alive.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the background `sleep` is gone and the
        code is 124.
    :rtype: None
    """
    pidfile = tmp_path / "pid"
    script = f"sleep 60 >/dev/null & echo $! > {pidfile}; wait"
    result = tooling.subprocess_runner(("sh", "-c", script), 1.0)
    assert result.returncode == tooling.TIMEOUT_CODE
    pid = int(pidfile.read_text())
    try:
        assert wait_until_gone(pid), "the grandchild survived the timeout"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_check_runs_are_niced_and_capped_at_ten_minutes() -> None:
    """
    Every step runs niced, with the rest of a 600 s budget as its cap.

    :returns: Nothing; a pass means the first step gets 600 and the next
        gets 600 minus what the first took.
    :rtype: None
    """
    runner = FakeRunner()
    tooling.time_check(runner, scripted_clock([100] * 12))
    caps = [call[1] for call in runner.calls[:4]]
    assert caps == [600, 500, 400, 300]
    assert runner.calls[4][1] == 600


def test_check_run_cut_by_the_cap_is_partial() -> None:
    """
    A step cut by the cap is `partial` and the later steps of that run are
    skipped.

    :returns: Nothing; a pass means the cut is named and not read as ok.
    :rtype: None
    """
    runner = FakeRunner(
        {"nice -n 19 make typecheck": tooling.RunResult(124, "")}
    )
    durations = [1, 600] * 3
    rows = tooling.time_check(runner, scripted_clock(durations))
    assert row_for(rows, "tooling.check.typecheck")["status"] == "partial"
    assert row_for(rows, "tooling.check.total")["status"] == "partial"
    assert row_for(rows, "tooling.check.lint")["status"] == "ok"
    assert len(runner.calls) == 6


def test_append_is_atomic_and_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A failed replace leaves the old file whole and no temp file behind.

    :param Path tmp_path: A temporary folder.
    :param pytest.MonkeyPatch monkeypatch: Breaks `os.replace`.
    :returns: Nothing; a pass means the original text is unchanged.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    original = "probe,median_s\ncli.help,0.5\n"
    path.write_text(original)

    def broken(*_args: object) -> None:
        raise OSError("disk")

    monkeypatch.setattr(tooling.os, "replace", broken)
    with pytest.raises(OSError, match="disk"):
        tooling.append_rows(path, [{"probe": "x"}])
    assert path.read_text() == original
    assert list(tmp_path.iterdir()) == [path]


def test_upgrade_keeps_columns_it_does_not_know(tmp_path: Path) -> None:
    """
    A column from a newer schema is kept, after the known ones.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the extra cell survives the rewrite.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    path.write_text("probe,future,median_s\ncli.help,keep,0.5\n")
    tooling.append_rows(path, [{"probe": "x"}])
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        read = list(reader)
    assert tuple(reader.fieldnames or ())[-1] == "future"
    assert read[0]["future"] == "keep"
    assert read[1]["future"] == ""


def test_default_csv_honors_crisol_perf_dir(tmp_path: Path) -> None:
    """
    `CRISOL_PERF_DIR` moves the file; without it the home folder is used.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means both paths are right.
    :rtype: None
    """
    moved = tooling.default_csv({"CRISOL_PERF_DIR": str(tmp_path)})
    assert moved == tmp_path / "perf.csv"
    home = tooling.default_csv({})
    assert home == Path.home() / ".local/share/crisol/perf/perf.csv"


def test_columns_equal_the_package_columns_by_source_text() -> None:
    """
    The script's `COLUMNS` and `perf_csv.COLUMNS` are the same tuple.

    :returns: Nothing; a pass means the two source files agree.
    :rtype: None
    """
    assert literal_columns(PERF_CSV_SOURCE) == tooling.COLUMNS
    assert literal_columns(SCRIPT) == literal_columns(PERF_CSV_SOURCE)


def literal_columns(path: Path) -> tuple[str, ...]:
    """
    Read the `COLUMNS` tuple of a source file without importing it.

    :param Path path: The Python file.
    :returns: The tuple of names.
    :rtype: tuple[str, ...]
    """
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "COLUMNS":  # type: ignore[attr-defined]
            value: tuple[str, ...] = ast.literal_eval(node.value)
            return value
    raise AssertionError("no COLUMNS")


def test_machine_text_matches_the_package_format() -> None:
    """
    The script's machine text equals `describe_machine` for the same facts.

    :returns: Nothing; a pass means one format in the whole file.
    :rtype: None
    """
    gpu = GpuInfo(0, "RTX 3090", 24576, 0, "550.1", ())
    profile = HardwareProfile((gpu,), 32000)

    class Detector:
        def detect(self) -> HardwareProfile:
            return profile

    expected = describe_machine("Ryzen 9", Detector())
    text = tooling.machine_text("Ryzen 9", 32000, "RTX 3090, 24576, 550.1")
    assert text == expected


def test_machine_text_without_gpu_or_cpu() -> None:
    """
    Unknown facts are left out and a missing GPU says `no GPU`.

    :returns: Nothing; a pass means the same rules as the package.
    :rtype: None
    """
    assert tooling.machine_text("", 0, "") == "no GPU"
    assert tooling.machine_text("X", 8, "") == "X; 8 MiB RAM; no GPU"


def test_cpu_and_ram_are_read_from_proc_text() -> None:
    """
    The processor name and the RAM come out of the `/proc` texts.

    :returns: Nothing; a pass means the first name and kB become MiB.
    :rtype: None
    """
    cpuinfo = "processor : 0\nmodel name\t: Ryzen 9\nmodel name : other\n"
    assert tooling.parse_cpu_name(cpuinfo) == "Ryzen 9"
    assert tooling.parse_ram_mb("MemTotal:  2048000 kB\n") == 2000
    assert tooling.parse_ram_mb("nothing") == 0


def test_tests_target_runs_pytest_niced_and_capped() -> None:
    """
    `tests` runs the fast suite once with durations, niced, 600 s cap.

    :returns: Nothing; a pass means the command and cap are right.
    :rtype: None
    """
    out = tooling.RunResult(0, PYTEST_SAMPLE)
    command = tooling.TESTS_COMMAND
    runner = FakeRunner({" ".join(command): out})
    tooling.time_tests(runner)
    assert runner.calls == [(command, 600)]
    assert command[:3] == NICE
    assert "--durations=20" in command


def test_tests_rows_are_named_like_the_package_probe() -> None:
    """
    The suite row and one row per slow test, as `probe_durations` names.

    :returns: Nothing; a pass means the names and the total agree.
    :rtype: None
    """
    out = tooling.RunResult(0, PYTEST_SAMPLE)
    runner = FakeRunner({" ".join(tooling.TESTS_COMMAND): out})
    rows = tooling.time_tests(runner)
    suite = row_for(rows, "tooling.suite.fast")
    assert (suite["median_s"], suite["status"]) == ("12.340", "ok")
    assert suite["note"] == "10 passed"
    first = "tooling.test.call.tests/unit/test_a.py::test_slow"
    assert row_for(rows, first)["median_s"] == "2.500"
    assert len(rows) == 4


def test_tests_nonzero_exit_is_partial() -> None:
    """
    A failing or cut pytest gives status `partial` on every row.

    :returns: Nothing; a pass means the exit code is in the note.
    :rtype: None
    """
    out = tooling.RunResult(1, PYTEST_SAMPLE)
    runner = FakeRunner({" ".join(tooling.TESTS_COMMAND): out})
    rows = tooling.time_tests(runner)
    assert {r["status"] for r in rows} == {"partial"}
    assert row_for(rows, "tooling.suite.fast")["note"] == "exit code 1"


def test_tests_unreadable_output_is_one_failed_row() -> None:
    """
    Output with no summary line gives one failed suite row.

    :returns: Nothing; a pass means no crash and the failure is visible.
    :rtype: None
    """
    runner = FakeRunner(
        {" ".join(tooling.TESTS_COMMAND): tooling.RunResult(0, "garbage")}
    )
    rows = tooling.time_tests(runner)
    assert [(r["probe"], r["status"]) for r in rows] == [
        ("tooling.suite.fast", "failed")
    ]


def test_duration_parser_agrees_with_the_package() -> None:
    """
    The script's parser reads the sample like `parse_durations`.

    :returns: Nothing; a pass means the same tests, total and pass count.
    :rtype: None
    """
    mine = tooling.parse_durations(PYTEST_SAMPLE)
    theirs = parse_durations(PYTEST_SAMPLE)
    assert mine[1] == theirs.total_s
    assert mine[2] == theirs.passed
    assert mine[0] == [(t.seconds, t.phase, t.test_id) for t in theirs.tests]


def test_main_tests_target_writes_rows(tmp_path: Path) -> None:
    """
    The `tests` target asks first, then writes the suite and test rows.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means four rows are in the file.
    :rtype: None
    """
    out = tooling.RunResult(0, PYTEST_SAMPLE)
    runner = FakeRunner({" ".join(tooling.TESTS_COMMAND): out})
    csv_path = tmp_path / "perf.csv"
    code = run_main(["tests", "--csv", str(csv_path)], runner, "y")
    with csv_path.open(newline="") as handle:
        read = list(csv.DictReader(handle))
    assert code == 0
    assert len(read) == 4


def test_the_runner_stops_a_slow_command_with_code_124() -> None:
    """
    A real command that outlives its cap is cut and answers 124.

    :returns: Nothing; a pass means code 124 (the code of `timeout(1)`),
        no output, and the call returned long before the command's 5 s.
    :rtype: None
    """
    started = time.monotonic()
    result = tooling.subprocess_runner(("sleep", "5"), 0.1)
    assert result.returncode == 124
    assert result.stdout == ""
    assert time.monotonic() - started < 4
