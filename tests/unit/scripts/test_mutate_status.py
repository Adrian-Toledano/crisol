"""Tests for `scripts/mutate_status.py`.

No test starts mutmut: the `mutants/` folder is built by hand in
`tmp_path` from fixture meta files. The script is loaded by path because
`scripts/` is not a package.

The file is ordered constants, functions, then tests.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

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
    spec = importlib.util.spec_from_file_location("mutate_status", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutate_status"] = module
    spec.loader.exec_module(module)
    return module


script = load_script()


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
