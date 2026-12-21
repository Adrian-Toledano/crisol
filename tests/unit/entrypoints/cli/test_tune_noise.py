"""Tests for `crisol tune noise`, driven with hand-made fake tune tools.

The numbers are canned; no test reads model output.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import replace
from io import StringIO
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    NoiseReport,
    ProgressFn,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import Repeatability
from crisol.entrypoints.cli import tune_noise, tune_run
from tests.unit.application.tuning.tool_support import unavailable_tools
from tests.unit.entrypoints.cli.test_tune_run import make_record

EXPERIMENT = Path("exp.yaml")
REPORT = NoiseReport(
    (
        Repeatability("gen_tps", 5, 40.0, 1.0, 2.5, 2.8),
        Repeatability("gpu_temp_c", 5, 0.0, 0.5, 0.0, 1.4),
    ),
    5,
)


class Calls:
    """
    What the fake tools were asked.

    :ivar int runs: How many times the noise run was called.
    :ivar list[str] questions: The questions asked of the user.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.runs = 0
        self.questions: list[str] = []


def make_tools(calls: Calls, estimate: RunEstimate | None = None) -> TuneTools:
    """
    Build tools whose estimate and noise run are scripted.

    :param Calls calls: Collects what was asked.
    :param RunEstimate | None estimate: The estimate; default is five
        runs in 12 minutes.
    :returns: The tools.
    :rtype: TuneTools
    """
    planned = estimate or RunEstimate(5, 12.0, None)

    def estimate_noise(path: Path) -> RunEstimate:
        del path
        return planned

    def run_noise(path: Path, on_progress: ProgressFn) -> NoiseReport:
        del path, on_progress
        calls.runs += 1
        return REPORT

    return replace(
        unavailable_tools(),
        estimate_noise=estimate_noise,
        run_noise=run_noise,
    )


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
    tune_noise.noise_command(console, tools, EXPERIMENT, yes=yes)
    return buffer.getvalue()


def answer_with(
    monkeypatch: pytest.MonkeyPatch, calls: Calls, reply: bool
) -> None:
    """
    Make standard input a terminal whose user gives one reply.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :param Calls calls: Where the questions are recorded.
    :param bool reply: The answer to every question.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)

    def answer(text: str, default: bool = False) -> bool:
        del default
        calls.questions.append(text)
        return reply

    monkeypatch.setattr(typer, "confirm", answer)


def test_asks_first_with_length_and_free_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the notice before the question.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the text gives the runs and minutes,
        says the GPU must be free, and one question was asked.
    :rtype: None
    """
    calls = Calls()
    answer_with(monkeypatch, calls, True)
    text = run_it(make_tools(calls))
    assert "5 runs" in text
    assert "12 minutes" in text
    assert "GPU must be free" in text
    assert len(calls.questions) == 1
    assert calls.runs == 1


def test_declining_runs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check that "no" stops before the first run.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the noise run did not start.
    :rtype: None
    """
    calls = Calls()
    answer_with(monkeypatch, calls, False)
    text = run_it(make_tools(calls))
    assert "nothing was run" in text
    assert calls.runs == 0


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
    assert calls.runs == 0


def test_yes_runs_without_a_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that `--yes` runs with no terminal.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the run happened and nothing was asked.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    run_it(make_tools(calls), yes=True)
    assert calls.runs == 1


def test_prints_the_spread_and_smallest_effect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the lines of the report.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means each response shows mean, spread, CV and
        the smallest visible effect, with a percent of the mean when the
        mean is not zero.
    :rtype: None
    """
    answer_with(monkeypatch, Calls(), True)
    text = run_it(make_tools(Calls()))
    assert "gen_tps: mean 40, sd 1, cv 2.5% over 5 runs" in text
    assert "smallest visible effect 2.8 (7.0% of the mean)" in text
    assert "gpu_temp_c: mean 0, sd 0.5" in text
    assert "smallest visible effect 1.4\n" in text
    assert "smaller than these cannot be told from noise" in text


def test_recorded_baselines_run_without_asking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that a noise run with nothing missing only reports.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means no question and the report is printed.
    :rtype: None
    """
    calls = Calls()
    answer_with(monkeypatch, calls, True)
    text = run_it(make_tools(calls, RunEstimate(0, 0.0, None)))
    assert calls.questions == []
    assert calls.runs == 1
    assert "gen_tps" in text


def test_tune_error_is_a_short_message() -> None:
    """
    Check that a refusing tool ends with exit code 1.

    :returns: None; a pass means `TuneError` became `typer.Exit(1)`.
    :rtype: None
    """

    def broken(path: Path) -> RunEstimate:
        del path
        raise TuneError("experiment file is invalid: factors")

    tools = replace(unavailable_tools(), estimate_noise=broken)
    with pytest.raises(typer.Exit) as raised:
        run_it(tools, yes=True)
    assert raised.value.exit_code == 1


def test_report_opens_with_the_repeat_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the first line of the report.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the report starts with "baseline
        repeated 5 times".
    :rtype: None
    """
    answer_with(monkeypatch, Calls(), True)
    text = run_it(make_tools(Calls()))
    assert "baseline repeated 5 times\n" in text


def test_notice_gives_the_run_count_and_minutes() -> None:
    """
    Check the notice shown before the question.

    :returns: None; a pass means the text is exactly the expected one,
        with the count of runs and the minutes.
    :rtype: None
    """
    text = tune_noise.noise_notice(RunEstimate(4, 12.0, None))
    assert text == (
        "This will run the baseline 4 times, about 12 minutes, "
        "restarting the server each time. The GPU must be free: close "
        "games, video and other programs that use it, or the "
        "measurements are not valid."
    )


def test_percent_of_the_mean_uses_the_size_of_the_mean() -> None:
    """
    Check the percent for a negative mean and a zero mean.

    :returns: None; a pass means a negative mean gives a positive percent
        and a zero mean gives no percent.
    :rtype: None
    """
    negative = tune_noise.response_line(
        Repeatability("offset", 5, -40.0, 1.0, 2.5, 2.8)
    )
    zero = tune_noise.response_line(
        Repeatability("offset", 5, 0.0, 1.0, 0.0, 2.8)
    )
    assert negative == (
        "offset: mean -40, sd 1, cv 2.5% over 5 runs; "
        "smallest visible effect 2.8 (7.0% of the mean)"
    )
    assert zero == (
        "offset: mean 0, sd 1, cv 0.0% over 5 runs; "
        "smallest visible effect 2.8"
    )


def test_a_response_that_was_not_measured_is_called_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    List every expected response, saying so for one that has no spread.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means "power_w: unavailable" follows the
        measured responses and the progress lines show it too.
    :rtype: None
    """
    answer_with(monkeypatch, Calls(), True)
    wanted = ("gen_tps", "power_w", "gpu_temp_c")
    calls = Calls()
    tools = make_tools(calls, RunEstimate(5, 12.0, None, wanted))
    report = replace(REPORT, responses=wanted)

    def run_noise(path: Path, on_progress: ProgressFn) -> NoiseReport:
        del path
        on_progress(make_record(1))
        return report

    text = run_it(replace(tools, run_noise=run_noise)).splitlines()
    assert (
        "  run 1 ok: gen_tps 42.5, power_w unavailable, gpu_temp_c unavailable"
        in text
    )
    start = [n for n, line in enumerate(text) if line.startswith("gen_tps:")]
    assert text[start[0] + 1].startswith("gpu_temp_c:")
    assert text[start[0] + 2] == "power_w: unavailable"
    assert text[-1] == (
        "effects smaller than these cannot be told from noise; an "
        "unavailable response was not measured twice."
    )
