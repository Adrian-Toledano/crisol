"""Tests for `crisol bench eval runs`.

They run the command through Typer's `CliRunner` on CSV files in a
temporary directory; the user's own eval file is never touched.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import append_eval_results
from crisol.entrypoints.cli import bench_eval_runs as runs_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.files.atomic_write import write_if_changed
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE
from tests.unit.entrypoints.cli.test_bench_eval_report import make_run

RUNNER = CliRunner()
WIDE = {"COLUMNS": "200"}


def run_runs(path: Path) -> Result:
    """
    Run `crisol bench eval runs --csv <path>`.

    :param Path path: The CSV file.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "eval", "runs", "--csv", str(path)]
    return RUNNER.invoke(app, command, env=WIDE)


def test_each_run_is_listed_with_its_id_rows_and_model(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and one line with the id, the row
        count and the model for each run.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, make_run("alpha", n=3), write_if_changed)
    append_eval_results(
        path, make_run("beta", n=5, minutes=7), write_if_changed
    )
    result = run_runs(path)
    text = ANSI_ESCAPE.sub("", result.output)
    assert result.exit_code == 0
    assert any(
        "run-0" in line and "alpha" in line and "3" in line
        for line in text.splitlines()
    )
    assert any(
        "run-7" in line and "beta" in line and "5" in line
        for line in text.splitlines()
    )


def test_a_missing_file_prints_a_hint_and_exits_zero(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0, a hint, and no file created.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    result = run_runs(path)
    assert result.exit_code == 0
    assert "no eval results" in result.output
    assert not path.exists()


def run_remove(path: Path, *args: str, answer: str | None = None) -> Result:
    """
    Run `crisol bench eval remove-run --csv <path> <args>`.

    :param Path path: The CSV file.
    :param str args: The run id and the options.
    :param str | None answer: Text typed at the question, if any.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "eval", "remove-run", "--csv", str(path), *args]
    return RUNNER.invoke(app, command, env=WIDE, input=answer)


def two_runs(path: Path) -> None:
    """
    Write two runs, `run-0` (3 rows) and `run-7` (5 rows).

    :param Path path: The CSV file.
    :returns: Nothing.
    :rtype: None
    """
    append_eval_results(path, make_run("alpha", n=3), write_if_changed)
    append_eval_results(
        path, make_run("beta", n=5, minutes=7), write_if_changed
    )


def test_yes_removes_the_run_and_says_how_many_rows(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0, the run's model and row count
        shown, and only the other run left in the file.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    result = run_remove(path, "run-0", "--yes")
    assert result.exit_code == 0
    assert "alpha" in result.output
    assert "removed 3 rows" in result.output
    assert "run-0" not in path.read_text(encoding="utf-8")
    assert "run-7" in path.read_text(encoding="utf-8")


def test_declining_the_question_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Pretends there is a terminal.
    :returns: None; a pass means exit 0, "nothing was changed" and the
        file bytes unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    before = path.read_bytes()
    monkeypatch.setattr(runs_module, "stdin_is_tty", lambda: True)
    result = run_remove(path, "run-0", answer="n\n")
    assert result.exit_code == 0
    assert "nothing was changed" in result.output
    assert path.read_bytes() == before


def test_no_terminal_and_no_yes_refuses_and_changes_nothing(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1, a message naming `--yes`, and the
        file bytes unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    before = path.read_bytes()
    result = run_remove(path, "run-0")
    assert result.exit_code == 1
    assert "--yes" in result.output
    assert path.read_bytes() == before


def test_an_unknown_run_id_is_an_error_and_changes_nothing(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1, the id and the `runs` command
        named, and the file bytes unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    before = path.read_bytes()
    result = run_remove(path, "nope", "--yes")
    assert result.exit_code == 1
    assert "nope" in result.output
    assert "bench eval runs" in result.output
    assert path.read_bytes() == before


def test_a_missing_file_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1, the file named, none created.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    result = run_remove(path, "run-0", "--yes")
    assert result.exit_code == 1
    assert "none.csv" in result.output
    assert not path.exists()
