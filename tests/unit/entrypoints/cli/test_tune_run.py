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
    AnalysisReport,
    BlockResult,
    ProgressFn,
    ResponseAnalysis,
    RunEstimate,
    StopReason,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Coefficient,
    FittedModel,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)
from crisol.entrypoints.cli import tune_run
from tests.unit.application.tuning.tool_support import unavailable_tools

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
        return replace(ESTIMATE, block=block)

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


def run_it(
    tools: TuneTools,
    yes: bool = False,
    block: int | None = None,
    max_minutes: float | None = None,
) -> str:
    """
    Run the command and return what it printed.

    :param TuneTools tools: The tools.
    :param bool yes: The `--yes` switch.
    :param int | None block: The `--block` option.
    :param float | None max_minutes: The `--max-minutes` option.
    :returns: The console text.
    :rtype: str
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    tune_run.run_command(
        console,
        tools,
        EXPERIMENT,
        yes=yes,
        block=block,
        max_minutes=max_minutes,
    )
    return buffer.getvalue()


def stopped(reason: StopReason, remaining: int) -> BlockResult:
    """
    Build a block result with one recorded run.

    :param StopReason reason: Why the block ended.
    :param int remaining: Runs still to do.
    :returns: The result.
    :rtype: BlockResult
    """
    return BlockResult(2, (make_record(5),), remaining, reason)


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


@pytest.mark.usefixtures("terminal")
def test_block_and_budget_reach_the_tools() -> None:
    """
    Check that `--block` and `--max-minutes` are passed on.

    :returns: None; a pass means the estimate and the run got the block,
        the run got the budget, and the notice names both.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls), block=2, max_minutes=15.0)
    assert calls.estimates == [(EXPERIMENT, 2)]
    assert calls.runs == [(EXPERIMENT, 2, 15.0)]
    assert "block 2" in text
    assert "15 minutes" in text


@pytest.mark.usefixtures("terminal")
def test_time_budget_message_says_how_to_resume() -> None:
    """
    Check the message when the budget ran out.

    :returns: None; a pass means it names the reason, the runs left and
        that running the same command resumes.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls, stopped(StopReason.TIME_BUDGET, 7))
    text = run_it(tools)
    assert "time budget" in text
    assert "7 runs left in block 2" in text
    assert "run the same command to resume" in text


@pytest.mark.usefixtures("terminal")
def test_interrupt_message_says_the_run_was_not_recorded() -> None:
    """
    Check the message after Ctrl-C.

    :returns: None; a pass means it says the run in progress was not
        recorded and how to resume.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls, stopped(StopReason.INTERRUPTED, 3))
    text = run_it(tools)
    assert "interrupted" in text
    assert "not recorded" in text
    assert "3 runs left in block 2" in text
    assert "run the same command to resume" in text


@pytest.mark.usefixtures("terminal")
def test_finished_block_does_not_offer_to_resume() -> None:
    """
    Check the message when the block is complete.

    :returns: None; a pass means it says the block is done and does not
        mention resuming.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls, stopped(StopReason.FINISHED, 0)))
    assert "block 2 is done" in text
    assert "resume" not in text


def test_question_defaults_to_no(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check that the safe answer is the default of the question.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means `typer.confirm` got `default=False`, so
        an empty answer declines.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    seen: list[bool] = []

    def capture(text: str, default: bool = True) -> bool:
        del text
        seen.append(default)
        return False

    monkeypatch.setattr(typer, "confirm", capture)
    run_it(make_tools(Calls()))
    assert seen == [False]


def test_notice_gives_the_budget_in_general_format() -> None:
    """
    Check the whole notice with a fractional time budget.

    :returns: None; a pass means the budget reads "7.5 minutes" and the
        notice is exactly the expected text.
    :rtype: None
    """
    text = tune_run.run_notice(ESTIMATE, 7.5)
    assert text == (
        "This will run 12 runs of block 1, about 20 minutes. The GPU "
        "must be free: close games, video and other programs that use "
        "it, or the measurements are not valid. It starts no new run "
        "after 7.5 minutes; the run in progress finishes."
    )


def test_record_line_shows_the_status_word() -> None:
    """
    Check the line of a good run and of a failed one.

    :returns: None; a pass means "ok" and "failed" lead the line, the
        good one lists its response and the failed one its error.
    :rtype: None
    """
    ok = tune_run.record_line(make_record(3))
    failed = tune_run.record_line(make_record(4, RunStatus.FAILED))
    assert ok == "  run 3 ok: gen_tps 42.5"
    assert failed == "  run 4 failed: server died"


def test_record_line_of_a_retried_run_keeps_values_and_note() -> None:
    """
    Check that a retried run that worked still lists its values.

    :returns: None; a pass means the line shows the response and then
        the note in brackets, not the note alone.
    :rtype: None
    """
    record = replace(make_record(5), error="retried once after: down")
    line = tune_run.record_line(record)
    assert line == "  run 5 ok: gen_tps 42.5 (retried once after: down)"


@pytest.mark.usefixtures("terminal")
def test_the_worst_corner_check_is_named_before_the_summary() -> None:
    """
    Say which run was the check of the worst corner.

    :returns: None; a pass means the line names the run and its status
        and comes before the "block is done" line, and a result without
        the check has no such line.
    :rtype: None
    """
    records = (make_record(1), make_record(2))
    checked = BlockResult(
        1, records, 0, StopReason.FINISHED, feasibility=make_record(9)
    )
    lines = run_it(make_tools(Calls(), checked)).splitlines()
    assert "worst corner checked first: run 9 ok" in lines
    at = lines.index("worst corner checked first: run 9 ok")
    assert lines[at + 1] == "block 1 is done: 2 runs recorded"
    plain = run_it(make_tools(Calls())).splitlines()
    assert not any("worst corner" in line for line in plain)


def test_a_response_nobody_measured_is_called_unavailable() -> None:
    """
    Name every expected response on the line of a run, never as zero.

    :returns: None; a pass means a missing response reads "unavailable",
        the expected order is kept, a measured response that was not
        expected still shows, and a failed run shows its error only.
    :rtype: None
    """
    ok = make_record(3)
    wanted = ("power_w", "gen_tps")
    line = tune_run.record_line(ok, wanted)
    assert line == "  run 3 ok: power_w unavailable, gen_tps 42.5"
    extra = tune_run.record_line(ok, ("power_w",))
    assert extra == "  run 3 ok: power_w unavailable, gen_tps 42.5"
    failed = tune_run.record_line(make_record(4, RunStatus.FAILED), wanted)
    assert failed == "  run 4 failed: server died"


@pytest.mark.usefixtures("terminal")
def test_the_progress_lines_use_the_expected_responses() -> None:
    """
    Show the unavailable response on each progress line of a block.

    :returns: None; a pass means the estimate's names reach the lines.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls)
    sensorless = replace(
        tools,
        estimate_run=lambda _path, _block: RunEstimate(
            12, 20.0, 1, ("gen_tps", "power_w")
        ),
    )
    text = run_it(sensorless)
    assert "  run 1 ok: gen_tps 42.5, power_w unavailable" in text


@pytest.mark.usefixtures("terminal")
def test_estimates_follow_the_summary() -> None:
    """
    Check that the estimates are printed after the block summary.

    :returns: None; a pass means the estimate line comes after the line
        that says the block is done.
    :rtype: None
    """
    calls = Calls()
    analysis = ResponseAnalysis(
        FittedModel(
            "gen_tps",
            (Coefficient("flash_attn", 1.0, 0.1, 10.0, True),),
            0.1,
            2,
            1,
            4,
            0.5,
        ),
        None,
        None,
    )
    report = AnalysisReport("exp", None, 4, 0, (analysis,), ())
    tools = replace(make_tools(calls), report=lambda _path: report)
    text = run_it(tools)
    assert text.index("is done") < text.index("estimate gen_tps")
