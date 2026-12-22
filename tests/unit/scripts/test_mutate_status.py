"""Tests for `scripts/mutate_status.py`.

No test starts mutmut: the `mutants/` folder is built by hand in
`tmp_path` from fixture meta files. The script is loaded by path because
`scripts/` is not a package.

The file is ordered constants, helpers, then tests.
"""

import contextlib
import importlib.util
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "mutate_status.py"
MODULE_A = "src/crisol/a.py"
MODULE_B = "src/crisol/b.py"


def load_script() -> ModuleType:
    """
    Load `scripts/mutate_status.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    scripts_dir = str(SCRIPT.parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("mutate_status", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutate_status"] = module
    spec.loader.exec_module(module)
    return module


script = load_script()


def environment(
    out: list[str], clock: Callable[[], float] = lambda: 200.0
) -> Any:
    """
    Build a scripted environment.

    :param list[str] out: Receives every printed line.
    :param Callable[[], float] clock: Returns the time.
    :returns: An environment whose sleep does nothing.
    :rtype: Any
    """
    return script.Environment(
        clock=clock, say=out.append, sleep=lambda _seconds: None
    )


def write_meta(
    folder: Path,
    module: str,
    codes: list[int | None],
    modified: float | None = None,
) -> Path:
    """
    Write a mutmut meta file for one module.

    :param Path folder: The `mutants/` folder.
    :param str module: The module path, such as `src/crisol/a.py`.
    :param list[int | None] codes: One exit code per mutant, None for a
        mutant not run yet.
    :param float | None modified: The modification time to set, if any.
    :returns: The meta file.
    :rtype: Path
    """
    path = folder / f"{module}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = {f"crisol.m.x_f__mutmut_{n}": c for n, c in enumerate(codes, 1)}
    path.write_text(json.dumps({"exit_code_by_key": keys}), encoding="utf-8")
    if modified is not None:
        os.utime(path, (modified, modified))
    return path


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        (None, "pending"),
        (2, "pending"),
        (1, "killed"),
        (3, "killed"),
        (0, "survived"),
        (36, "timeout"),
        (24, "timeout"),
        (-24, "timeout"),
        (152, "timeout"),
        (255, "timeout"),
        (35, "suspicious"),
        (-11, "suspicious"),
        (-9, "suspicious"),
        (99, "suspicious"),
        (5, "other"),
        (33, "other"),
        (34, "other"),
        (37, "other"),
    ],
)
def test_an_exit_code_maps_to_the_status_mutmut_gives_it(
    code: int | None, kind: str
) -> None:
    """
    Classify one exit code.

    :param int | None code: The exit code in a meta file.
    :param str kind: The expected kind.
    :returns: None. A pass means the code maps as mutmut maps it.
    :rtype: None
    """
    assert script.classify(code) == kind


def test_a_meta_file_is_counted_by_kind(tmp_path: Path) -> None:
    """
    Count the mutants of one module.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means each kind is counted and pending
        mutants are not done.
    :rtype: None
    """
    meta = write_meta(tmp_path, MODULE_A, [1, 1, 0, 36, 35, 5, None, None])
    status = script.read_module(meta, MODULE_A)
    assert status.name == MODULE_A
    assert status.total == 8
    assert status.counts == {
        "killed": 2,
        "survived": 1,
        "timeout": 1,
        "suspicious": 1,
        "other": 1,
        "pending": 2,
    }
    assert status.done == 6


def test_a_meta_file_that_is_not_json_is_an_empty_module(
    tmp_path: Path,
) -> None:
    """
    Read a meta file that mutmut is writing right now.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a half-written file counts zero mutants
        instead of raising.
    :rtype: None
    """
    meta = tmp_path / "x.py.meta"
    meta.write_text("{", encoding="utf-8")
    assert script.read_module(meta, "x.py").total == 0


def test_a_run_adds_up_the_modules_named_in_files(tmp_path: Path) -> None:
    """
    Read a run limited to some files.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means only the named modules count, even when
        their mutants are all pending, and other modules are ignored.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    write_meta(tmp_path, MODULE_B, [None, None, None])
    write_meta(tmp_path, "src/crisol/c.py", [0, 0, 0, 0])
    run = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    assert [m.name for m in run.modules] == [MODULE_A, MODULE_B]
    assert run.total == 5
    assert run.done == 2
    assert run.counts["survived"] == 1


def test_without_files_only_modules_with_results_count(
    tmp_path: Path,
) -> None:
    """
    Read a run when the files are not given.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means modules with no result yet are left
        out, because mutmut writes a meta file for every module.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None])
    write_meta(tmp_path, MODULE_B, [None, None])
    run = script.read_run(tmp_path, ())
    assert [m.name for m in run.modules] == [MODULE_A]


def test_the_current_module_is_the_unfinished_one_touched_last(
    tmp_path: Path,
) -> None:
    """
    Name the module being worked on.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the newest meta file with pending
        mutants wins over a newer finished one.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None], modified=100.0)
    write_meta(tmp_path, MODULE_B, [1, 1], modified=200.0)
    write_meta(tmp_path, "src/crisol/c.py", [1, None], modified=50.0)
    run = script.read_run(tmp_path, (MODULE_A, MODULE_B, "src/crisol/c.py"))
    assert run.current == MODULE_A


def test_a_finished_run_has_no_current_module(tmp_path: Path) -> None:
    """
    Read a run with nothing pending.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means there is no current module and the run
        is finished.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    run = script.read_run(tmp_path, (MODULE_A,))
    assert run.current is None
    assert run.finished


def test_a_missing_folder_is_an_empty_run(tmp_path: Path) -> None:
    """
    Read a folder that does not exist.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means no modules, zero mutants and not
        finished.
    :rtype: None
    """
    run = script.read_run(tmp_path / "mutants", ())
    assert run.modules == ()
    assert run.total == 0
    assert not run.finished


def test_the_report_shows_done_of_total_and_each_count(
    tmp_path: Path,
) -> None:
    """
    Format a run in progress.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the report gives done of total with the
        share, every count and the module being worked on.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 1, 0, 36, 35, 5, None, None, None, 1])
    run = script.read_run(tmp_path, (MODULE_A,))
    assert script.format_status(run).splitlines() == [
        "mutants 7/10 (70%), running",
        "killed 3, survived 1, timed out 1, suspicious 1, other 1",
        f"module {MODULE_A}",
    ]


def test_the_report_of_a_finished_run_says_so(tmp_path: Path) -> None:
    """
    Format a run with nothing pending.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the first line says finished and no
        module line is shown.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    run = script.read_run(tmp_path, (MODULE_A,))
    lines = script.format_status(run).splitlines()
    assert lines[0] == "mutants 2/2 (100%), finished"
    assert len(lines) == 2


def test_the_report_of_an_empty_run_says_nothing_was_found(
    tmp_path: Path,
) -> None:
    """
    Format a run with no meta files.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one line says there are no mutants yet.
    :rtype: None
    """
    run = script.read_run(tmp_path / "mutants", ())
    assert script.format_status(run) == "no mutants found yet"


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0s"),
        (44.6, "45s"),
        (59, "59s"),
        (130, "2m10s"),
        (3599, "59m59s"),
        (3660, "1h01m"),
        (7380, "2h03m"),
    ],
)
def test_a_duration_is_written_in_seconds_minutes_or_hours(
    seconds: float, text: str
) -> None:
    """
    Format a duration.

    :param float seconds: The duration.
    :param str text: The expected text.
    :returns: None. A pass means the unit changes at one minute and one
        hour.
    :rtype: None
    """
    assert script.format_duration(seconds) == text


def test_the_time_left_comes_from_the_rate_so_far() -> None:
    """
    Estimate the time left.

    :returns: None. A pass means 10 mutants in 100 seconds leave 900
        seconds for 90 more.
    :rtype: None
    """
    assert script.time_left(100.0, done=10, remaining=90) == 900.0


@pytest.mark.parametrize(
    ("elapsed", "done"),
    [(100.0, 4), (100.0, 0), (0.0, 50)],
)
def test_the_time_left_is_unknown_when_too_little_is_done(
    elapsed: float, done: int
) -> None:
    """
    Refuse to guess from too little data.

    :param float elapsed: Seconds since the run began.
    :param int done: Mutants done.
    :returns: None. A pass means fewer than five mutants, or no elapsed
        time, give None.
    :rtype: None
    """
    assert script.time_left(elapsed, done=done, remaining=10) is None


def test_the_timing_of_a_running_run_counts_up_to_now(
    tmp_path: Path,
) -> None:
    """
    Time a run in progress.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the elapsed time is now minus the time
        mutmut finished collecting statistics, and the time left follows
        the rate.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1] * 10 + [None] * 10, modified=150.0)
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=100.0, now=200.0)
    assert timing == script.Timing(elapsed=100.0, left=100.0)


def test_the_timing_of_a_finished_run_stops_at_the_last_write(
    tmp_path: Path,
) -> None:
    """
    Time a run that has ended.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the elapsed time ends at the last meta
        file write, so it does not grow, and nothing is left.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1] * 10, modified=160.0)
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=100.0, now=999.0)
    assert timing == script.Timing(elapsed=60.0, left=0.0)


def test_without_a_start_the_timing_is_unknown(tmp_path: Path) -> None:
    """
    Time a run before mutmut finished collecting statistics.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means neither elapsed nor left is known.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [None, None])
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=None, now=10.0)
    assert timing == script.Timing(elapsed=None, left=None)


def test_the_stats_file_gives_the_start_of_the_run(tmp_path: Path) -> None:
    """
    Read when the mutants began to run.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the start is the modification time of
        `mutmut-stats.json`, and None when the file is missing.
    :rtype: None
    """
    assert script.run_started(tmp_path) is None
    stats = tmp_path / "mutmut-stats.json"
    stats.write_text("{}", encoding="utf-8")
    os.utime(stats, (321.0, 321.0))
    assert script.run_started(tmp_path) == 321.0


def test_the_report_shows_elapsed_and_time_left() -> None:
    """
    Format the timing lines.

    :returns: None. A pass means a known timing prints both values, an
        unknown estimate says unknown and a missing start explains why.
    :rtype: None
    """
    known = script.Timing(elapsed=125.0, left=3700.0)
    no_estimate = script.Timing(elapsed=30.0, left=None)
    no_start = script.Timing(elapsed=None, left=None)
    assert script.timing_line(known) == "elapsed 2m05s, left about 1h01m"
    assert script.timing_line(no_estimate) == "elapsed 30s, left unknown"
    assert script.timing_line(script.Timing(9.0, 0.0)) == (
        "elapsed 9s, nothing left"
    )
    assert script.timing_line(no_start) == (
        "elapsed unknown, mutmut is collecting test statistics"
    )


def test_a_report_with_timing_has_the_timing_line_last(
    tmp_path: Path,
) -> None:
    """
    Format a run with its timing.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the timing line follows the module.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None])
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.Timing(elapsed=10.0, left=None)
    lines = script.format_status(run, timing).splitlines()
    assert lines[-1] == "elapsed 10s, left unknown"
    assert lines[-2] == f"module {MODULE_A}"


def test_main_prints_the_status_once(tmp_path: Path) -> None:
    """
    Run the script once.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one report is printed with the timing
        of the folder given and the exit code is 0.
    :rtype: None
    """
    write_meta(tmp_path / "mutants", MODULE_A, [1] * 10 + [None] * 10)
    stats = tmp_path / "mutants" / "mutmut-stats.json"
    stats.write_text("{}", encoding="utf-8")
    os.utime(stats, (100.0, 100.0))
    out: list[str] = []
    argv = ["--folder", str(tmp_path / "mutants"), MODULE_A]
    assert script.main(argv, environment(out)) == 0
    assert len(out) == 1
    assert out[0].splitlines()[0] == "mutants 10/20 (50%), running"
    assert out[0].splitlines()[-1] == "elapsed 1m40s, left about 1m40s"


def test_main_splits_comma_separated_files(tmp_path: Path) -> None:
    """
    Take files as `make mutate` does.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a comma list names two modules.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1])
    write_meta(tmp_path, MODULE_B, [None])
    out: list[str] = []
    argv = ["--folder", str(tmp_path), f"{MODULE_A},{MODULE_B}"]
    script.main(argv, environment(out))
    assert out[0].splitlines()[0] == "mutants 1/2 (50%), running"


def test_watch_reprints_until_the_run_finishes(tmp_path: Path) -> None:
    """
    Watch a run that ends after two looks.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the status is printed until it says
        finished, then the script stops with exit code 0.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None])
    out: list[str] = []
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        write_meta(tmp_path, MODULE_A, [1, 1])

    env = script.Environment(clock=lambda: 5.0, say=out.append, sleep=sleep)
    argv = ["--folder", str(tmp_path), "--watch", "--interval", "10", MODULE_A]
    assert script.main(argv, env) == 0
    assert [text.splitlines()[0] for text in out] == [
        "mutants 1/2 (50%), running",
        "mutants 2/2 (100%), finished",
    ]
    assert sleeps == [10.0]


def test_the_default_folder_and_interval_are_mutants_and_ten_seconds() -> None:
    """
    Read the defaults of the command line.

    :returns: None. A pass means no arguments give `mutants` and 10
        seconds, as the Makefile targets rely on.
    :rtype: None
    """
    args = script.parse_args([])
    assert args.folder == Path("mutants")
    assert args.interval == 10.0
    assert args.watch is False
    assert args.files == []


def test_a_named_module_without_a_meta_file_keeps_the_run_unfinished(
    tmp_path: Path,
) -> None:
    """
    Read a run where module B has no meta file yet.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the run is not finished while a named
        module has no meta file or only pending mutants.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    missing = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    assert not missing.finished
    write_meta(tmp_path, MODULE_B, [None, None])
    pending = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    assert not pending.finished


def test_watch_does_not_stop_while_a_named_module_is_pending(
    tmp_path: Path,
) -> None:
    """
    Watch a run whose module A is finished and module B has not begun.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the loop sleeps until module B ends.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    write_meta(tmp_path, MODULE_B, [None, None])
    out: list[str] = []
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        write_meta(tmp_path, MODULE_B, [1, 1])

    env = script.Environment(clock=lambda: 5.0, say=out.append, sleep=sleep)
    files = f"{MODULE_A},{MODULE_B}"
    argv = ["--folder", str(tmp_path), "--watch", files]
    assert script.main(argv, env) == 0
    assert sleeps == [10.0]
    assert out[-1].splitlines()[0] == "mutants 4/4 (100%), finished"


def test_watch_without_files_is_an_error_with_exit_code_2(
    tmp_path: Path,
) -> None:
    """
    Watch without naming the files of the run.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one line asks for FILES and the exit code
        is 2.
    :rtype: None
    """
    out: list[str] = []
    argv = ["--folder", str(tmp_path), "--watch"]
    assert script.main(argv, environment(out)) == 2
    assert len(out) == 1
    assert "FILES" in out[0]


def test_watch_ends_on_a_line_that_says_finished(tmp_path: Path) -> None:
    """
    Watch a run that ends right after the first look.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the run ends between the first read and
        the loop check, and the last line printed still says finished.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None])
    out: list[str] = []
    ticks: list[float] = []

    def clock() -> float:
        ticks.append(1.0)
        write_meta(tmp_path, MODULE_A, [1, 1])
        return 5.0

    argv = ["--folder", str(tmp_path), "--watch", MODULE_A]
    assert script.main(argv, environment(out, clock)) == 0
    assert out[-1].splitlines()[0] == "mutants 2/2 (100%), finished"


def test_a_run_with_results_older_than_the_stats_file_is_resumed(
    tmp_path: Path,
) -> None:
    """
    Time a run that mutmut resumed or repeated.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a meta file with results older than the
        start gives no elapsed time and no estimate, and says resumed.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1] * 10, modified=50.0)
    write_meta(tmp_path, MODULE_B, [1] * 10 + [None] * 10, modified=150.0)
    run = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    timing = script.timing_of(run, started=100.0, now=200.0)
    assert timing == script.Timing(None, None, resumed=True)
    assert script.timing_line(timing) == (
        "elapsed unknown, left unknown, resumed run"
    )


def test_a_pending_meta_older_than_the_stats_file_is_not_a_resume(
    tmp_path: Path,
) -> None:
    """
    Time a fresh run whose module B has not begun.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means an old meta file with no results does
        not mark the run as resumed.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1] * 10 + [None] * 10, modified=150.0)
    write_meta(tmp_path, MODULE_B, [None] * 5, modified=50.0)
    run = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    timing = script.timing_of(run, started=100.0, now=200.0)
    assert not timing.resumed
    assert timing.elapsed == 100.0


def test_a_finished_run_without_a_stats_file_says_elapsed_unknown(
    tmp_path: Path,
) -> None:
    """
    Time a finished run whose stats file is gone.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the line says elapsed unknown and does
        not blame test statistics collection.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0])
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=None, now=10.0)
    assert timing == script.Timing(elapsed=None, left=0.0)
    assert script.timing_line(timing) == "elapsed unknown"


def test_a_finished_resumed_run_says_resumed(tmp_path: Path) -> None:
    """
    Time a finished run that had earlier results.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the line says elapsed unknown and
        resumed run.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 0], modified=50.0)
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=100.0, now=200.0)
    assert script.timing_line(timing) == "elapsed unknown, resumed run"


def test_files_with_a_leading_dot_slash_match_the_meta_files(
    tmp_path: Path,
) -> None:
    """
    Take files as a shell completes them.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means `./src/crisol/a.py` names the same module
        as `src/crisol/a.py` and is reported without the `./`.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, None])
    out: list[str] = []
    argv = ["--folder", str(tmp_path), f"./{MODULE_A}"]
    script.main(argv, environment(out))
    assert out[0].splitlines()[0] == "mutants 1/2 (50%), running"
    assert f"module {MODULE_A}" in out[0].splitlines()


def test_the_estimate_needs_exactly_five_done() -> None:
    """
    Pin the floor of the estimate.

    :returns: None. A pass means five mutants done give a number and
        four give None.
    :rtype: None
    """
    assert script.time_left(100.0, done=5, remaining=10) == 200.0
    assert script.time_left(100.0, done=4, remaining=10) is None


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(59, "59s"), (60, "1m00s"), (3599, "59m59s"), (3600, "1h00m")],
)
def test_a_duration_changes_unit_exactly_at_the_boundary(
    seconds: float, text: str
) -> None:
    """
    Format the durations on each side of a unit boundary.

    :param float seconds: The duration.
    :param str text: The expected text.
    :returns: None. A pass means 60 is a minute and 3600 is an hour.
    :rtype: None
    """
    assert script.format_duration(seconds) == text


@pytest.mark.parametrize(("done", "share"), [(1, "33%"), (2, "67%")])
def test_the_share_is_rounded_not_truncated(
    tmp_path: Path, done: int, share: str
) -> None:
    """
    Show the share of a run of three mutants.

    :param Path tmp_path: A temporary folder.
    :param int done: Mutants with a result.
    :param str share: The expected share.
    :returns: None. A pass means the share is rounded to the nearest
        whole percent.
    :rtype: None
    """
    codes = [1] * done + [None] * (3 - done)
    write_meta(tmp_path, MODULE_A, codes)
    run = script.read_run(tmp_path, (MODULE_A,))
    assert f"({share})" in script.progress_line(run)


def test_a_start_after_now_gives_zero_elapsed(tmp_path: Path) -> None:
    """
    Time a run whose start is ahead of the clock.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the elapsed time is clamped to 0.0.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1] * 10 + [None], modified=400.0)
    run = script.read_run(tmp_path, (MODULE_A,))
    timing = script.timing_of(run, started=300.0, now=200.0)
    assert timing.elapsed == 0.0
    assert timing.resumed is False


@pytest.mark.parametrize("left", [0.5, 1.0])
def test_a_small_time_left_is_not_nothing_left(left: float) -> None:
    """
    Write a time left that is above zero.

    :param float left: Seconds left.
    :returns: None. A pass means only exactly 0 reads `nothing left`.
    :rtype: None
    """
    timing = script.Timing(elapsed=10.0, left=left)
    line = script.timing_line(timing)
    assert "nothing left" not in line
    assert "left about" in line


def test_nothing_left_is_only_for_exactly_zero() -> None:
    """
    Write a time left of zero.

    :returns: None. A pass means 0 reads `nothing left`.
    :rtype: None
    """
    timing = script.Timing(elapsed=10.0, left=0.0)
    assert script.timing_line(timing) == "elapsed 10s, nothing left"


def test_the_last_write_is_the_latest_modification(tmp_path: Path) -> None:
    """
    Find when a run was last written.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the later of two times is given, and an
        empty run gives 0.0.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1], modified=300.0)
    write_meta(tmp_path, MODULE_B, [1], modified=100.0)
    run = script.read_run(tmp_path, (MODULE_A, MODULE_B))
    assert run.last_write == 300.0
    assert script.RunStatus(()).last_write == 0.0


def test_the_interval_option_sets_the_wait_between_looks(
    tmp_path: Path,
) -> None:
    """
    Watch with and without `--interval`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the sleep gets 3.0 with `--interval 3`
        and 10.0 without it.
    :rtype: None
    """
    for extra, expected in ((["--interval", "3"], 3.0), ([], 10.0)):
        write_meta(tmp_path, MODULE_A, [1, None])
        sleeps: list[float] = []

        def sleep(seconds: float, sleeps: list[float] = sleeps) -> None:
            sleeps.append(seconds)
            write_meta(tmp_path, MODULE_A, [1, 1])

        env = script.Environment(
            clock=lambda: 5.0, say=lambda _text: None, sleep=sleep
        )
        argv = ["--folder", str(tmp_path), "--watch", *extra, MODULE_A]
        assert script.main(argv, env) == 0
        assert sleeps == [expected]


def test_file_parts_have_no_empty_entries() -> None:
    """
    Split file arguments with stray commas.

    :returns: None. A pass means empty parts are dropped.
    :rtype: None
    """
    assert script.split_files(["a.py,,b.py"]) == ("a.py", "b.py")
    assert script.split_files([""]) == ()
    assert script.split_files([",", "a.py,"]) == ("a.py",)


@pytest.mark.parametrize("content", ["[1, 2]", '{"exit_code_by_key": [1]}'])
def test_a_meta_file_of_the_wrong_shape_has_no_mutants(
    tmp_path: Path, content: str
) -> None:
    """
    Read a meta file whose JSON has the wrong shape.

    :param Path tmp_path: A temporary folder.
    :param str content: The file content.
    :returns: None. A pass means it reads as zero mutants, no crash.
    :rtype: None
    """
    path = tmp_path / "a.meta"
    path.write_text(content, encoding="utf-8")
    status = script.read_module(path, MODULE_A)
    assert status.total == 0


class StopWatching(Exception):
    """
    Raised by a fake sleep to end a watch that would not stop.
    """


def watch_with_limit(
    tmp_path: Path, argv_extra: list[str], limit: int, finish_at: int
) -> int:
    """
    Run `main` with a sleep that raises after `limit` calls.

    :param Path tmp_path: A temporary folder with an unfinished run.
    :param list[str] argv_extra: Extra arguments, such as `--watch`.
    :param int limit: Sleeps allowed before `StopWatching` is raised.
    :param int finish_at: The sleep number that finishes the run, 0 for
        never.
    :returns: The number of sleeps made.
    :rtype: int
    """
    calls = 0

    def sleep(_seconds: float) -> None:
        nonlocal calls
        calls += 1
        if calls == finish_at:
            write_meta(tmp_path, MODULE_A, [1, 1])
        if calls >= limit:
            raise StopWatching

    env = script.Environment(
        clock=lambda: 5.0, say=lambda _text: None, sleep=sleep
    )
    argv = ["--folder", str(tmp_path), *argv_extra, MODULE_A]
    with contextlib.suppress(StopWatching):
        script.main(argv, env)
    return calls


def test_watch_sleeps_only_while_the_run_is_unfinished(
    tmp_path: Path,
) -> None:
    """
    Check when the watch loop sleeps.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a finished run never sleeps, a running
        one sleeps until it finishes, and without `--watch` there is no
        sleep.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, [1, 1])
    assert watch_with_limit(tmp_path, ["--watch"], 5, 0) == 0
    write_meta(tmp_path, MODULE_A, [1, None])
    assert watch_with_limit(tmp_path, ["--watch"], 9, 3) == 3
    write_meta(tmp_path, MODULE_A, [1, None])
    assert watch_with_limit(tmp_path, [], 5, 0) == 0
