"""Tests for `crisol tune confirm`.

They drive the command function with a hand-made `TuneTools`; no GPU, no
llama-swap and no real terminal are used.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import typer

from crisol.application.tuning.tools import (
    ConfirmReport,
    GuardOutcome,
    ProgressFn,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import ConfirmVerdict, RunKind, RunRecord
from crisol.entrypoints.cli.tune_confirm import (
    confirm_command,
    guard_line,
    print_progress,
)
from tests.unit.application.tuning.store_support import make_record
from tests.unit.application.tuning.tool_support import unavailable_tools

FILE = Path("experiment.yaml")
ESTIMATE = RunEstimate(runs=4, minutes=12.0, block=None)
GUARD = GuardOutcome("coding", 40, 3, 1, 0.625, False)
PASSED = ConfirmReport(ConfirmVerdict(True, ()), (make_record(1),), GUARD)
FAILED = ConfirmReport(
    ConfirmVerdict(False, ("gain below the noise bar",)),
    (make_record(1),),
    None,
)


class FakeConfirm:
    """
    A confirm tool that records its calls.

    :ivar ConfirmReport report: What it returns.
    :ivar list[Path] calls: The paths it was called with.
    """

    def __init__(self, report: ConfirmReport) -> None:
        """
        Store the report.

        :param ConfirmReport report: What to return.
        """
        self.report = report
        self.calls: list[Path] = []

    def __call__(self, path: Path, progress: ProgressFn) -> ConfirmReport:
        """
        Report one progress record and return the report.

        :param Path path: The experiment file.
        :param ProgressFn progress: The progress callback.
        :returns: The stored report.
        :rtype: ConfirmReport
        """
        self.calls.append(path)
        for record in self.report.records:
            progress(record)
        return self.report


def make_tools(confirm: FakeConfirm) -> TuneTools:
    """
    Build a bundle with only the confirmation tools.

    :param FakeConfirm confirm: The confirm tool.
    :returns: The bundle.
    :rtype: TuneTools
    """
    return replace(
        unavailable_tools(),
        estimate_confirm=lambda _path: ESTIMATE,
        confirm=confirm,
    )


def answer(value: bool, questions: list[str]) -> Callable[[str], bool]:
    """
    Build an ask function that records the question.

    :param bool value: The answer to give.
    :param list[str] questions: Where the questions are recorded.
    :returns: The ask function.
    :rtype: Callable[[str], bool]
    """

    def ask(question: str) -> bool:
        """
        Record the question and answer.

        :param str question: The question.
        :returns: The fixed answer.
        :rtype: bool
        """
        questions.append(question)
        return value

    return ask


def test_yes_runs_without_asking(capsys: pytest.CaptureFixture[str]) -> None:
    """
    `--yes` runs the confirmation and prints the passing verdict.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means no question, one call, "passed" printed.
    :rtype: None
    """
    fake = FakeConfirm(PASSED)
    questions: list[str] = []
    confirm_command(
        make_tools(fake), FILE, True, answer(False, questions), lambda: False
    )
    assert fake.calls == [FILE]
    assert questions == []
    assert "confirmation passed" in capsys.readouterr().out


def test_asks_with_length_and_free_gpu(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Without `--yes` on a terminal it states the cost, then asks.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means the notice has runs, minutes and the free
        GPU warning, and the question was asked before the run.
    :rtype: None
    """
    fake = FakeConfirm(PASSED)
    questions: list[str] = []
    confirm_command(
        make_tools(fake), FILE, False, answer(True, questions), lambda: True
    )
    out = capsys.readouterr().out
    assert "4 runs" in out
    assert "12 minutes" in out
    assert "GPU must be free" in out
    assert len(questions) == 1
    assert fake.calls == [FILE]


def test_declining_runs_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    """
    Answering no runs nothing.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means no call and "nothing was run".
    :rtype: None
    """
    fake = FakeConfirm(PASSED)
    confirm_command(
        make_tools(fake), FILE, False, answer(False, []), lambda: True
    )
    assert fake.calls == []
    assert "nothing was run" in capsys.readouterr().out


def test_refuses_without_terminal_unless_yes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Without a terminal and without `--yes` it refuses and runs nothing.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means exit code 1, a message naming `--yes`, no
        call.
    :rtype: None
    """
    fake = FakeConfirm(PASSED)
    with pytest.raises(typer.Exit) as raised:
        confirm_command(
            make_tools(fake), FILE, False, answer(True, []), lambda: False
        )
    assert raised.value.exit_code == 1
    assert "--yes" in capsys.readouterr().err
    assert fake.calls == []


def test_failed_confirmation_lists_failures_and_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    A confirmation that did not pass prints why and exits with code 1.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means the failure line is printed and code 1.
    :rtype: None
    """
    with pytest.raises(typer.Exit) as raised:
        confirm_command(
            make_tools(FakeConfirm(FAILED)),
            FILE,
            True,
            answer(True, []),
            lambda: False,
        )
    assert raised.value.exit_code == 1
    assert "gain below the noise bar" in capsys.readouterr().out


def test_prints_guard_counts(capsys: pytest.CaptureFixture[str]) -> None:
    """
    The quality guard counts are printed.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means suite, better and worse counts appear.
    :rtype: None
    """
    confirm_command(
        make_tools(FakeConfirm(PASSED)),
        FILE,
        True,
        answer(True, []),
        lambda: False,
    )
    out = capsys.readouterr().out
    assert "coding" in out
    assert "3 better" in out
    assert "1 worse" in out


def test_tune_error_becomes_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    A `TuneError` from a tool is printed and exits with code 1.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means "error: " plus the message on stderr.
    :rtype: None
    """

    def broken(_path: Path) -> RunEstimate:
        """
        Fail like a service.

        :param Path _path: Ignored.
        :returns: Never.
        :rtype: RunEstimate
        :raises TuneError: Always.
        """
        raise TuneError("no best point to confirm")

    tools = replace(unavailable_tools(), estimate_confirm=broken)
    with pytest.raises(typer.Exit) as raised:
        confirm_command(tools, FILE, True, answer(True, []), lambda: False)
    assert raised.value.exit_code == 1
    assert "error: no best point to confirm" in capsys.readouterr().err


def test_progress_line_per_run(capsys: pytest.CaptureFixture[str]) -> None:
    """
    Each finished run prints one progress line.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means two records give two "run N" lines.
    :rtype: None
    """
    records: tuple[RunRecord, ...] = (make_record(1), make_record(2))
    report = ConfirmReport(ConfirmVerdict(True, ()), records, GUARD)
    confirm_command(
        make_tools(FakeConfirm(report)),
        FILE,
        True,
        answer(True, []),
        lambda: False,
    )
    out = capsys.readouterr().out
    assert "run 1" in out
    assert "run 2" in out


def test_guard_line_is_exact_for_loss_and_no_loss() -> None:
    """
    The guard line carries the right verdict word for each outcome.

    :returns: None. A pass means the whole line is as expected for a loss
        and for no loss, so the two words cannot be swapped.
    :rtype: None
    """
    loss = guard_line(GuardOutcome("coding", 40, 1, 9, 0.02, True))
    clean = guard_line(GuardOutcome("coding", 40, 3, 1, 0.625, False))
    assert loss == (
        "quality guard coding: 40 items, 1 better, 9 worse, p 0.020: "
        "loss found"
    )
    assert clean == (
        "quality guard coding: 40 items, 3 better, 1 worse, p 0.625: no loss"
    )


def test_guard_line_p_value_text() -> None:
    """
    The p-value has three decimals, or "n/a" when there is none.

    :returns: None. A pass means None gives "p n/a" and 0.0456 gives
        "p 0.046".
    :rtype: None
    """
    none = guard_line(GuardOutcome("coding", 40, 0, 0, None, False))
    rounded = guard_line(GuardOutcome("coding", 40, 1, 2, 0.0456, False))
    assert ", p n/a: " in none
    assert ", p 0.046: " in rounded


def test_progress_line_is_exact(capsys: pytest.CaptureFixture[str]) -> None:
    """
    The progress line names the order, kind, status and seconds.

    :param pytest.CaptureFixture[str] capsys: Captured output.
    :returns: None. A pass means a run 2 at the center prints
        "run 2 (center): ok, 12 s".
    :rtype: None
    """
    record = make_record(2)
    planned = replace(record.planned, kind=RunKind.CENTER)
    print_progress(replace(record, planned=planned, duration_s=12.0))
    assert capsys.readouterr().out == "run 2 (center): ok, 12 s\n"
