"""Tests for `crisol bench eval runs`.

They run the command through Typer's `CliRunner` on CSV files in a
temporary directory; the user's own eval file is never touched.

The file is ordered constants, functions, then tests.
"""

import dataclasses
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import append_eval_results
from crisol.application.evals.run_list import RunSummary
from crisol.domain.evals import EvalResult
from crisol.entrypoints.cli import bench_eval_runs as runs_module
from crisol.entrypoints.cli.bench_report import MISSING
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.files.atomic_write import write_if_changed
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE
from tests.unit.entrypoints.cli.test_bench_eval_report import make_run

RUNNER = CliRunner()
WIDE = {"COLUMNS": "200"}
# Positions in the whitespace-split cells of a run's line.
ROWS_CELL = 1
MODELS_CELL = 2
SUITES_CELL = 3
MODE_CELL = 4
HEADER_LINE = (
    "at,model,preset,think,suite,item_id,passed,detail,"
    "completion_tokens,server_build,run_id,item_hash,mode\n"
)
LINES_FOR_TWO_RUNS = 3  # the header and one line per run


def run_runs(path: Path) -> Result:
    """
    Run `crisol bench eval runs --csv <path>`.

    :param Path path: The CSV file.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "eval", "runs", "--csv", str(path)]
    return RUNNER.invoke(app, command, env=WIDE)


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


def cells_of(text: str, run_id: str) -> list[str]:
    """
    Split the line of one run into whitespace-separated cells.

    :param str text: The printed table, without colours.
    :param str run_id: The run whose line is wanted.
    :returns: The cells of the one line that starts with the run id.
    :rtype: list[str]
    """
    lines = [
        line.split()
        for line in text.splitlines()
        if line.split()[:1] == [run_id]
    ]
    assert len(lines) == 1
    return lines[0]


def with_mode(results: list[EvalResult], mode: str) -> list[EvalResult]:
    """
    Give every result the run mode.

    :param list[EvalResult] results: The rows.
    :param str mode: The mode.
    :returns: Copies with that mode.
    :rtype: list[EvalResult]
    """
    return [dataclasses.replace(result, mode=mode) for result in results]


def with_run_id(result: EvalResult, run_id: str) -> EvalResult:
    """
    Move a result to another run.

    :param EvalResult result: The row.
    :param str run_id: The run id.
    :returns: A copy with that run id.
    :rtype: EvalResult
    """
    return dataclasses.replace(result, run_id=run_id)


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
    first = cells_of(text, "run-0")
    second = cells_of(text, "run-7")
    assert (first[ROWS_CELL], first[MODELS_CELL]) == ("3", "alpha")
    assert (second[ROWS_CELL], second[MODELS_CELL]) == ("5", "beta")
    assert len(text.splitlines()) == LINES_FOR_TWO_RUNS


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


def test_a_run_with_a_mode_shows_it_and_one_without_shows_the_placeholder(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the mode cell of each run's line holds
        the mode, or the placeholder, and the suite cell holds the suite.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(
        path, with_mode(make_run("alpha", n=3), "quick"), write_if_changed
    )
    append_eval_results(
        path, make_run("beta", n=5, minutes=7), write_if_changed
    )
    text = ANSI_ESCAPE.sub("", run_runs(path).output)
    with_it = cells_of(text, "run-0")
    without = cells_of(text, "run-7")
    assert with_it[MODE_CELL] == "quick"
    assert without[MODE_CELL] == MISSING
    assert with_it[SUITES_CELL] == "gsm8k"


@pytest.mark.parametrize("content", ["", "header-only"])
def test_an_existing_file_with_no_rows_prints_the_hint(
    tmp_path: Path, content: str
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param str content: Empty, or the current header only.
    :returns: None; a pass means exit 0, the hint naming the file, and the
        file unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    if content:
        path.write_text(HEADER_LINE, encoding="utf-8")
    else:
        path.write_text("", encoding="utf-8")
    before = path.read_bytes()
    result = run_runs(path)
    assert result.exit_code == 0
    assert "no eval results" in result.output
    assert path.read_bytes() == before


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
    summary = "run run-0: 3 rows, models alpha, suites gsm8k, mode -"
    assert summary in result.output
    assert f"removed 3 rows of run run-0 from {path}" in result.output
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


def test_yes_works_without_a_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Makes sure there is no terminal
        and that nobody is asked.
    :returns: None; a pass means exit 0 and the run removed.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)

    def fail_if_asked(question: str) -> bool:
        raise AssertionError(question)

    monkeypatch.setattr(runs_module, "stdin_is_tty", lambda: False)
    monkeypatch.setattr(runs_module, "ask_user", fail_if_asked)
    result = run_remove(path, "run-0", "--yes")
    assert result.exit_code == 0
    assert "run-0" not in path.read_text(encoding="utf-8")


def test_answering_yes_at_the_question_removes_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Pretends there is a terminal.
    :returns: None; a pass means exit 0, the removal said, the run gone
        and no "nothing was changed".
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    monkeypatch.setattr(runs_module, "stdin_is_tty", lambda: True)
    result = run_remove(path, "run-0", answer="y\n")
    assert result.exit_code == 0
    assert "removed 3 rows" in result.output
    assert "nothing was changed" not in result.output
    assert "run-0" not in path.read_text(encoding="utf-8")


def test_cells_join_many_values_and_format_the_date() -> None:
    """
    :returns: None; a pass means models, suites and modes are joined with
        a comma and a space, and the date is year-month-day hour:minute.
    :rtype: None
    """
    summary = RunSummary(
        run_id="r1",
        rows=7,
        models=("m1", "m2"),
        suites=("s1", "s2"),
        modes=("quick", "slow"),
        at=datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC),
    )
    assert runs_module.summary_cells(summary) == [
        "r1",
        "7",
        "m1, m2",
        "s1, s2",
        "quick, slow",
        "2026-03-04 05:06",
    ]
    assert runs_module.describe(summary) == (
        "run r1: 7 rows, models m1, m2, suites s1, s2, mode quick, slow"
    )


def test_the_hint_for_an_empty_file_is_the_whole_sentence(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the hint names the file and the command
        that creates results, in full.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    output = run_runs(path).output
    hint = f"no eval results in {path}. Run `crisol bench eval` to create"
    assert " ".join(output.split()).startswith(hint)
    assert " ".join(output.split()).endswith("to create some.")


def test_runs_with_an_unknown_header_exits_one_naming_the_file(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 and a message with the file name
        and the header problem, not "None".
    :rtype: None
    """
    path = tmp_path / "bad.csv"
    path.write_text("x,y\n1,2\n", encoding="utf-8")
    result = run_runs(path)
    assert result.exit_code == 1
    assert "error: " in result.output
    assert "bad.csv" in result.output
    assert "unknown header" in result.output


def test_the_refusal_without_a_terminal_says_what_to_do(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the whole refusal message is printed.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    output = " ".join(run_remove(path, "run-0").output.split())
    assert (
        "error: this would ask before removing the run, but there is no "
        "terminal; add --yes to do it anyway." in output
    )


def test_the_question_and_the_decline_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Records the question and says
        no.
    :returns: None; a pass means the question is the expected one and the
        reply to a no is a line that is exactly "nothing was changed".
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    two_runs(path)
    asked: list[str] = []

    def say_no(question: str) -> bool:
        asked.append(question)
        return False

    monkeypatch.setattr(runs_module, "stdin_is_tty", lambda: True)
    monkeypatch.setattr(runs_module, "ask_user", say_no)
    result = run_remove(path, "run-0")
    assert asked == ["Remove these rows from the eval CSV?"]
    assert "nothing was changed" in result.output.splitlines()


def test_remove_run_matches_the_whole_run_id_only(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means removing `a1` leaves run `a12` alone, and
        a prefix that is no run exits 1 and changes nothing.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    short = [with_run_id(r, "a1") for r in make_run("alpha", n=2)]
    long = [with_run_id(r, "a12") for r in make_run("beta", n=3)]
    append_eval_results(path, short, write_if_changed)
    append_eval_results(path, long, write_if_changed)
    before = path.read_bytes()
    prefix = run_remove(path, "a", "--yes")
    assert prefix.exit_code == 1
    assert "no run 'a'" in prefix.output
    assert path.read_bytes() == before
    exact = run_remove(path, "a1", "--yes")
    text = path.read_text(encoding="utf-8")
    assert exact.exit_code == 0
    assert "removed 2 rows of run a1" in exact.output
    assert ",a1," not in text
    assert text.count(",a12,") == 3


def test_remove_run_on_a_missing_file_does_not_ask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Pretends there is a terminal
        and fails if anybody is asked.
    :returns: None; a pass means exit 1, a message that says the file does
        not exist, and no question.
    :rtype: None
    """

    def fail_if_asked(question: str) -> bool:
        raise AssertionError(question)

    monkeypatch.setattr(runs_module, "stdin_is_tty", lambda: True)
    monkeypatch.setattr(runs_module, "ask_user", fail_if_asked)
    path = tmp_path / "none.csv"
    result = run_remove(path, "run-0")
    assert result.exit_code == 1
    assert "none.csv: no such eval CSV file" in " ".join(result.output.split())


def test_a_directory_as_the_csv_is_an_error_not_a_traceback(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means `runs` exits 1 with a message and the
        exception is the clean exit, not an OSError.
    :rtype: None
    """
    result = run_runs(tmp_path)
    assert result.exit_code == 1
    assert "error: " in result.output
    assert isinstance(result.exception, SystemExit)


def test_a_long_run_id_is_never_wrapped_in_a_narrow_terminal() -> None:
    """
    :returns: None; a pass means that at a width of 60 columns the whole
        run id is printed on one line, so it can be copied.
    :rtype: None
    """
    run_id = "20261222T101500Z-a1b2c3d4e5f6a7b8c9d0e1f2"
    summary = RunSummary(
        run_id=run_id,
        rows=7,
        models=("model-one", "model-two"),
        suites=("suite-one",),
        modes=("quick",),
        at=datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC),
    )
    narrow = Console(width=60, file=io.StringIO(), color_system=None)
    narrow.print(runs_module.make_table((summary,)))
    output = cast(io.StringIO, narrow.file).getvalue()
    assert any(run_id in line for line in output.splitlines())
