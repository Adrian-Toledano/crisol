"""Tests for `crisol bench eval runs`.

They run the command through Typer's `CliRunner` on CSV files in a
temporary directory; the user's own eval file is never touched.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import append_eval_results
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
