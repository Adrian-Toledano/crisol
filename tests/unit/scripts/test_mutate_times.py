"""Tests for `scripts/mutate_times.py`.

No test starts mutmut: the `mutants/` folder is built by hand in
`tmp_path` from fixture meta and stats files. The script is loaded by path
because `scripts/` is not a package.

The file is ordered constants, helpers, then tests.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "mutate_times.py"
STATUS_SCRIPT = SCRIPT.with_name("mutate_status.py")
MODULE_A = "src/crisol/a.py"
MODULE_B = "src/crisol/b.py"
FUNC_A = "crisol.a.x_one"
FUNC_B = "crisol.b.x_two"


def load_script() -> ModuleType:
    """
    Load `scripts/mutate_times.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    scripts_dir = str(SCRIPT.parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("mutate_times", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutate_times"] = module
    spec.loader.exec_module(module)
    return module


script = load_script()


def load_status_script() -> ModuleType:
    """
    Load `scripts/mutate_status.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    spec = importlib.util.spec_from_file_location(
        "mutate_status", STATUS_SCRIPT
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


status_script = load_status_script()


def write_meta(
    folder: Path, name: str, results: dict[str, tuple[int | None, Any]]
) -> None:
    """
    Write a meta file the way mutmut does.

    :param Path folder: The `mutants/` folder.
    :param str name: The module path.
    :param dict[str, tuple[int | None, Any]] results: Exit code and
        seconds by mutant key.
    :returns: None.
    :rtype: None
    """
    path = folder / f"{name}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "exit_code_by_key": {k: v[0] for k, v in results.items()},
        "durations_by_key": {k: v[1] for k, v in results.items()},
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def write_stats(folder: Path, stats_time: Any, tests: dict[str, int]) -> None:
    """
    Write a stats file the way mutmut does.

    :param Path folder: The `mutants/` folder.
    :param Any stats_time: Seconds of the stats phase, or None.
    :param dict[str, int] tests: Number of covering tests by function.
    :returns: None.
    :rtype: None
    """
    covering = {
        func: [f"tests/t.py::t{i}" for i in range(count)]
        for func, count in tests.items()
    }
    data = {"tests_by_mangled_function_name": covering}
    if stats_time is not None:
        data["stats_time"] = stats_time
    (folder / "mutmut-stats.json").write_text(
        json.dumps(data), encoding="utf-8"
    )


def build_run(folder: Path) -> None:
    """
    Build a small finished run of two modules.

    :param Path folder: The `mutants/` folder.
    :returns: None.
    :rtype: None
    """
    write_meta(
        folder,
        MODULE_A,
        {
            f"{FUNC_A}__mutmut_1": (1, 1.0),
            f"{FUNC_A}__mutmut_2": (0, 3.0),
            f"{FUNC_A}__mutmut_3": (36, 2.0),
        },
    )
    write_meta(
        folder,
        MODULE_B,
        {f"{FUNC_B}__mutmut_1": (1, 4.0), f"{FUNC_B}__mutmut_2": (None, None)},
    )
    write_stats(folder, 12.5, {FUNC_A: 3, FUNC_B: 7})


def test_a_module_gets_its_count_total_mean_and_slowest(
    tmp_path: Path,
) -> None:
    """
    Check the per module numbers.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means module A has 3 mutants, 6 seconds, a
        mean of 2 and its slowest mutant is the 3 second one.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, ())
    by_name = {row.name: row for row in report.modules}
    row = by_name[MODULE_A]
    assert (row.mutants, row.seconds, row.mean) == (3, 6.0, 2.0)
    assert (row.slowest.key, row.slowest.seconds) == (
        f"{FUNC_A}__mutmut_2",
        3.0,
    )


def test_a_mutant_without_a_duration_is_not_counted(tmp_path: Path) -> None:
    """
    Check that pending mutants are left out.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means module B has one timed mutant, not two.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, ())
    by_name = {row.name: row for row in report.modules}
    assert by_name[MODULE_B].mutants == 1


def test_files_limit_the_modules(tmp_path: Path) -> None:
    """
    Check that named files select the modules.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means only module B is reported.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, (MODULE_B,))
    assert [row.name for row in report.modules] == [MODULE_B]


def test_the_run_totals_baseline_and_tests_per_function(
    tmp_path: Path,
) -> None:
    """
    Check the whole run numbers.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means 10 mutant seconds, a 12.5 second
        baseline and 3, 5 and 7 tests as min, median and max.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, ())
    assert report.total_seconds == 10.0
    assert report.baseline == 12.5
    assert report.tests_per_function == (3, 5.0, 7)


def test_time_is_split_by_result_kind(tmp_path: Path) -> None:
    """
    Check the seconds per killed, survived and timed out mutants.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means 5 killed, 3 survived, 2 timed out.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, ())
    assert report.by_kind == {"killed": 5.0, "survived": 3.0, "timeout": 2.0}


def test_mutants_are_listed_slowest_first(tmp_path: Path) -> None:
    """
    Check the top list.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the 4, 3, 2 and 1 second mutants in
        that order.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, ())
    assert [m.seconds for m in report.slowest] == [4.0, 3.0, 2.0, 1.0]


def test_only_five_slowest_are_kept(tmp_path: Path) -> None:
    """
    Check the top list is capped at five.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means 5 of 8 mutants are listed.
    :rtype: None
    """
    results: dict[str, tuple[int | None, Any]] = {
        f"{FUNC_A}__mutmut_{i}": (1, float(i)) for i in range(8)
    }
    write_meta(tmp_path, MODULE_A, results)
    report = script.read_report(tmp_path, ())
    assert [m.seconds for m in report.slowest] == [7.0, 6.0, 5.0, 4.0, 3.0]


def test_a_missing_stats_file_makes_the_baseline_unknown(
    tmp_path: Path,
) -> None:
    """
    Check the run without a stats file.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means no baseline, no test counts and the text
        says unknown.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, {f"{FUNC_A}__mutmut_1": (1, 1.0)})
    report = script.read_report(tmp_path, ())
    assert report.baseline is None
    assert report.tests_per_function is None
    assert "stats phase unknown" in script.format_report(report)


def test_a_missing_folder_gives_an_empty_report(tmp_path: Path) -> None:
    """
    Check the folder that does not exist.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means no modules and a plain message.
    :rtype: None
    """
    report = script.read_report(tmp_path / "none", ())
    assert report.modules == ()
    assert script.format_report(report) == "no timed mutants found yet"


def test_a_half_written_meta_file_is_skipped(tmp_path: Path) -> None:
    """
    Check the file mutmut is writing.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the broken file adds no module.
    :rtype: None
    """
    build_run(tmp_path)
    broken = tmp_path / "src/crisol/c.py.meta"
    broken.write_text('{"exit_code_by', encoding="utf-8")
    report = script.read_report(tmp_path, ())
    assert len(report.modules) == 2


def test_the_text_has_the_three_parts(tmp_path: Path) -> None:
    """
    Check the printed report.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means module rows, run lines and the top list
        are present.
    :rtype: None
    """
    build_run(tmp_path)
    text = script.format_report(script.read_report(tmp_path, ()))
    assert MODULE_A in text
    assert "mutant seconds 10.0s, stats phase 12.5s" in text
    assert "tests per mutated function: min 3, median 5, max 7" in text
    assert "killed 5.0s (50%)" in text
    assert "slowest mutants" in text
    assert f"{FUNC_B}__mutmut_1" in text


def test_csv_appends_one_row_per_module_with_one_header(
    tmp_path: Path,
) -> None:
    """
    Check the CSV is appended to, not overwritten.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means one header and four rows after two
        runs.
    :rtype: None
    """
    build_run(tmp_path)
    target = tmp_path / "out" / "times.csv"
    out: list[str] = []
    env = script.Environment(say=out.append, today=lambda: "2026-01-02")
    argv = ["--folder", str(tmp_path), "--csv", str(target)]
    assert script.main(argv, env) == 0
    assert script.main(argv, env) == 0
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "date,module,mutants,seconds"
    assert len(lines) == 5
    assert f"2026-01-02,{MODULE_A},3,6.000" in lines


def test_without_csv_nothing_is_written(tmp_path: Path) -> None:
    """
    Check that printing alone writes no file.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the folder has only the fixture files
        and the report was printed.
    :rtype: None
    """
    build_run(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    out: list[str] = []
    env = script.Environment(say=out.append, today=lambda: "2026-01-02")
    assert script.main(["--folder", str(tmp_path)], env) == 0
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
    assert MODULE_A in out[0]


def test_split_files_handles_commas_and_dot_slash() -> None:
    """
    Check the FILES argument forms.

    :returns: None; a pass means commas split and `./` is dropped.
    :rtype: None
    """
    assert script.split_files(["./a.py,b.py", "c.py"]) == (
        "a.py",
        "b.py",
        "c.py",
    )


def test_a_run_of_zero_second_mutants_still_prints(tmp_path: Path) -> None:
    """
    Check the share line when every timed mutant took 0.0 seconds.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the report prints with 0% shares and
        does not divide by zero.
    :rtype: None
    """
    write_meta(tmp_path, "f.py", {"f__mutmut_1": (1, 0.0)})
    text = script.format_report(script.read_report(tmp_path, ()))
    assert "time by result: killed 0.0s (0%)" in text


@pytest.mark.parametrize(
    "code",
    [0, 1, 2, 3, 5, 24, 33, 34, 35, 36, 37, 152, 255, -24, None, 99],
)
def test_both_scripts_classify_every_code_the_same(code: int | None) -> None:
    """
    Check the two scripts agree on the kind of an exit code.

    :param int | None code: An exit code of a meta file.
    :returns: None; a pass means `mutate_times` and `mutate_status` give
        the same kind for the code.
    :rtype: None
    """
    assert script.kind_of(code) == status_script.classify(code)


def test_an_interrupted_mutant_is_not_timed(tmp_path: Path) -> None:
    """
    Check that exit code 2 (interrupted) is left out like a pending one.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means only the mutant with code 1 is counted.
    :rtype: None
    """
    results: dict[str, tuple[int | None, Any]] = {
        f"{FUNC_A}__mutmut_1": (1, 1.0),
        f"{FUNC_A}__mutmut_2": (2, 5.0),
    }
    write_meta(tmp_path, MODULE_A, results)
    report = script.read_report(tmp_path, ())
    assert report.total_seconds == 1.0


def test_a_named_file_without_a_meta_file_is_reported(
    tmp_path: Path,
) -> None:
    """
    Check the line for a named file that has no meta file.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the text says `no meta file for:` with
        the name, and that it is not the "no timed mutants" message.
    :rtype: None
    """
    build_run(tmp_path)
    report = script.read_report(tmp_path, (MODULE_A, "src/crisol/z.py"))
    text = script.format_report(report)
    assert "no meta file for: src/crisol/z.py" in text
    assert MODULE_A in text


def test_only_unknown_named_files_say_no_meta_file(tmp_path: Path) -> None:
    """
    Check the text when nothing named has a meta file.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the missing-file line, not the
        "no timed mutants found yet" message.
    :rtype: None
    """
    report = script.read_report(tmp_path, ("x.py",))
    assert script.format_report(report) == "no meta file for: x.py"


def test_a_bool_is_not_a_duration(tmp_path: Path) -> None:
    """
    Check that `true` in a meta file is not read as 1 second.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the mutant with a bool duration is left
        out.
    :rtype: None
    """
    results: dict[str, tuple[int | None, Any]] = {
        f"{FUNC_A}__mutmut_1": (1, True),
        f"{FUNC_A}__mutmut_2": (1, 2.0),
    }
    write_meta(tmp_path, MODULE_A, results)
    assert script.read_report(tmp_path, ()).total_seconds == 2.0


def test_a_bool_stats_time_is_unknown(tmp_path: Path) -> None:
    """
    Check that a bool `stats_time` is not read as 1 second.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the baseline is unknown.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, {f"{FUNC_A}__mutmut_1": (1, 1.0)})
    write_stats(tmp_path, True, {FUNC_A: 1})
    assert script.read_report(tmp_path, ()).baseline is None


def test_a_function_missing_from_the_stats_counts_zero_tests(
    tmp_path: Path,
) -> None:
    """
    Check a mutated function the stats file does not list.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the minimum is 0 and the max is 4.
    :rtype: None
    """
    build_run(tmp_path)
    write_stats(tmp_path, 1.0, {FUNC_A: 4})
    report = script.read_report(tmp_path, ())
    assert report.tests_per_function == (0, 2.0, 4)


def test_an_existing_empty_csv_gets_the_header(tmp_path: Path) -> None:
    """
    Check the CSV file that exists with no bytes.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the header is the first line.
    :rtype: None
    """
    build_run(tmp_path)
    target = tmp_path / "times.csv"
    target.write_text("", encoding="utf-8")
    script.append_csv(target, "2026-01-02", script.read_report(tmp_path, ()))
    first = target.read_text(encoding="utf-8").splitlines()[0]
    assert first == "date,module,mutants,seconds"


def test_a_kind_with_no_mutants_shows_zero(tmp_path: Path) -> None:
    """
    Check the time by result line when a kind is absent.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means survived and timed out show 0.0s (0%).
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, {f"{FUNC_A}__mutmut_1": (1, 2.0)})
    text = script.format_report(script.read_report(tmp_path, ()))
    assert (
        "time by result: killed 2.0s (100%), survived 0.0s (0%), "
        "timed out 0.0s (0%)"
    ) in text


def test_a_non_numeric_stats_time_is_unknown(tmp_path: Path) -> None:
    """
    Check a `stats_time` that is text.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the baseline is unknown.
    :rtype: None
    """
    write_meta(tmp_path, MODULE_A, {f"{FUNC_A}__mutmut_1": (1, 1.0)})
    write_stats(tmp_path, "slow", {FUNC_A: 1})
    assert script.read_report(tmp_path, ()).baseline is None


def test_a_string_exit_code_is_not_counted(tmp_path: Path) -> None:
    """
    Check that the exit code "1" (text) is not a code.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means only the integer-coded mutant counts.
    :rtype: None
    """
    results: dict[str, tuple[Any, Any]] = {
        f"{FUNC_A}__mutmut_1": ("1", 5.0),
        f"{FUNC_A}__mutmut_2": (1, 2.0),
    }
    write_meta(tmp_path, MODULE_A, results)
    assert script.read_report(tmp_path, ()).total_seconds == 2.0
