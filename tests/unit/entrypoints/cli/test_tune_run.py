"""Tests for `crisol tune run`, driven with hand-made fake tune tools.

No test reads model output: the tools are plain functions that return
canned estimates and results.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    BlockResult,
    ProgressFn,
    RunEstimate,
    StopReason,
    TuneError,
    TuneTools,
    unavailable_tools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)
from crisol.entrypoints.cli import tune_run

EXPERIMENT = Path("exp.yaml")
ESTIMATE = RunEstimate(runs=12, minutes=20.0, block=1)


class Calls:
    """
    What the fake tools were asked.

    :ivar list[tuple[Path, int | None]] estimates: The estimate calls.
    :ivar list[tuple[Path, int | None, float | None]] runs: The block
        calls.
    :ivar list[str] questions: The questions asked of the user.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.estimates: list[tuple[Path, int | None]] = []
        self.runs: list[tuple[Path, int | None, float | None]] = []
        self.questions: list[str] = []


def make_record(order: int, status: RunStatus = RunStatus.OK) -> RunRecord:
    """
    Build one run record.

    :param int order: The run order.
    :param RunStatus status: How the run ended.
    :returns: The record, with one response unless it failed.
    :rtype: RunRecord
    """
    planned = PlannedRun(order, 1, order, RunKind.CORNER, 1, (1.0,))
    failed = status is RunStatus.FAILED
    return RunRecord(
        planned,
        status,
        RunSetting(()),
        () if failed else (("gen_tps", 42.5),),
        StartState(40.0, False, 0, False),
        "b1",
        datetime(2026, 12, 20, tzinfo=UTC),
        30.0,
        "server died" if failed else "",
    )


def make_tools(calls: Calls, result: BlockResult | None = None) -> TuneTools:
    """
    Build tools whose estimate and block run are scripted.

    :param Calls calls: Collects what was asked.
    :param BlockResult | None result: The block result; default is a
        finished block of two runs.
    :returns: The tools.
    :rtype: TuneTools
    """
    records = (make_record(1), make_record(2))
    outcome = result or BlockResult(1, records, 0, StopReason.FINISHED)

    def estimate(path: Path, block: int | None) -> RunEstimate:
        calls.estimates.append((path, block))
        return ESTIMATE

    def run_block(
        path: Path,
        block: int | None,
        max_minutes: float | None,
        on_progress: ProgressFn,
    ) -> BlockResult:
        calls.runs.append((path, block, max_minutes))
        for record in outcome.done:
            on_progress(record)
        return outcome

    return replace(
        unavailable_tools(), estimate_run=estimate, run_block=run_block
    )


def say_no(text: str, default: bool = False) -> bool:
    """
    Answer "no" to every question.

    :param str text: The question.
    :param bool default: The default answer.
    :returns: False.
    :rtype: bool
    """
    del text, default
    return False


def run_it(tools: TuneTools, yes: bool = False) -> str:
    """
    Run the command and return what it printed.

    :param TuneTools tools: The tools.
    :param bool yes: The `--yes` switch.
    :returns: The console text.
    :rtype: str
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    tune_run.run_command(console, tools, EXPERIMENT, yes=yes)
    return buffer.getvalue()


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Calls:
    """
    Make standard input a terminal whose user answers yes.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: Where the questions are recorded.
    :rtype: Calls
    """
    calls = Calls()
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)

    def answer(text: str, default: bool = False) -> bool:
        del default
        calls.questions.append(text)
        return True

    monkeypatch.setattr(typer, "confirm", answer)
    return calls


def test_asks_first_with_length_and_free_gpu(terminal: Calls) -> None:
    """
    Check the notice before the question.

    :param Calls terminal: The recorded questions.
    :returns: None; a pass means the text gives the runs and minutes and
        says the GPU must be free, and a question was asked.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls))
    assert "12 runs" in text
    assert "20 minutes" in text
    assert "GPU must be free" in text
    assert len(terminal.questions) == 1
    assert len(calls.runs) == 1


@pytest.mark.usefixtures("terminal")
def test_declining_runs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check that "no" stops before the first run.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means no block ran and the text says so.
    :rtype: None
    """
    monkeypatch.setattr(typer, "confirm", say_no)
    calls = Calls()
    text = run_it(make_tools(calls))
    assert "nothing was run" in text
    assert calls.runs == []


def test_no_terminal_without_yes_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that a question without a terminal is an error.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means exit code 1 and nothing ran.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls))
    assert raised.value.exit_code == 1
    assert calls.runs == []


def test_yes_skips_the_question_without_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that `--yes` runs with no terminal and no question.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the block ran and the notice was shown.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    text = run_it(make_tools(calls), yes=True)
    assert "GPU must be free" in text
    assert len(calls.runs) == 1


@pytest.mark.usefixtures("terminal")
def test_prints_one_line_per_finished_run() -> None:
    """
    Check the progress lines.

    :returns: None; a pass means each run has a line with its order, status
        and response, and a closing line counts the runs.
    :rtype: None
    """
    text = run_it(make_tools(Calls()))
    assert "run 1" in text
    assert "run 2" in text
    assert "gen_tps 42.5" in text
    assert "2 runs recorded" in text


def test_tune_error_is_a_short_message() -> None:
    """
    Check that a refusing tool ends with exit code 1.

    :returns: None; a pass means `TuneError` became `typer.Exit(1)`.
    :rtype: None
    """

    def broken(path: Path, block: int | None) -> RunEstimate:
        del path, block
        raise TuneError("experiment file is invalid: factors")

    tools = replace(unavailable_tools(), estimate_run=broken)
    with pytest.raises(typer.Exit) as raised:
        run_it(tools, yes=True)
    assert raised.value.exit_code == 1


def test_nothing_left_does_not_ask(terminal: Calls) -> None:
    """
    Check that a finished block says so and runs nothing.

    :param Calls terminal: Records the questions.
    :returns: None; a pass means no question, no run, and a message.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls)

    def done(path: Path, block: int | None) -> RunEstimate:
        del path, block
        return RunEstimate(0, 0.0, 1)

    tools = replace(tools, estimate_run=done)
    text = run_it(tools)
    assert "nothing left to run" in text
    assert terminal.questions == []
    assert calls.runs == []
