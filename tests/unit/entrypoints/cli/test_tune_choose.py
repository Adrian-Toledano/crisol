"""Tests for `crisol tune choose`.

They drive the command function with a hand-made `TuneTools`; no model,
GPU or file is involved.

The file is ordered constants, functions, then tests.
"""

import io
import re
from dataclasses import replace
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    ChooseReport,
    TuneError,
    unavailable_tools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    MeasuredPoint,
    Prediction,
)
from crisol.entrypoints.cli.tune_choose import choose_command

FILE = Path("experiment.yaml")


def candidate(tight: bool = False) -> Candidate:
    """
    Build a candidate with two predictions.

    :param bool tight: Whether an interval crosses a limit.
    :returns: The candidate.
    :rtype: Candidate
    """
    return Candidate(
        coded=(1.0, -1.0),
        predictions=(
            Prediction("gen_tps", 120.0, 115.0, 125.0),
            Prediction("vram_mb", 7000.0, 6900.0, 7100.0),
        ),
        tight=tight,
        changes=1,
    )


def best_choice(tight: bool = False) -> Choice:
    """
    Build a BEST conclusion.

    :param bool tight: Whether the candidate is tight.
    :returns: The choice, with one warning.
    :rtype: Choice
    """
    return Choice(
        outcome=ChoiceOutcome.BEST,
        candidate=candidate(tight),
        gain=20.0,
        noise_bar=2.5,
        warnings=("best point sits on the edge of the range",),
    )


def point(coded: tuple[float, ...], tps: float, ok: bool) -> MeasuredPoint:
    """
    Build a measured point that has only the speed.

    :param tuple[float, ...] coded: The coded point.
    :param float tps: The mean speed.
    :param bool ok: Whether it is within the limits.
    :returns: The point.
    :rtype: MeasuredPoint
    """
    return MeasuredPoint(
        coded=coded, means=(("gen_tps", tps),), runs=3, within_limits=ok
    )


def report_of(choice: Choice | None = None) -> ChooseReport:
    """
    Build a report with a baseline, a Pareto listing and a setting.

    :param Choice | None choice: The conclusion, or the BEST one.
    :returns: The report.
    :rtype: ChooseReport
    """
    best = point((1.0, -1.0), 118.0, True)
    return ChooseReport(
        experiment="ctx-kv-batch",
        choice=choice or best_choice(),
        baseline=(("gen_tps", 100.0), ("vram_mb", 7500.0)),
        pareto=(best, point((-1.0, -1.0), 95.0, False)),
        best_measured=best,
        setting=RunSetting(
            flags=("--cache-type-k q8_0", "--batch-size 512"),
            context_length=8192,
        ),
    )


def run_choose(report: ChooseReport | TuneError) -> str:
    """
    Run the command with a tool that returns or raises.

    :param ChooseReport | TuneError report: What the tool does.
    :returns: Everything printed to the console.
    :rtype: str
    """

    def tool(path: Path) -> ChooseReport:
        """
        Return or raise the prepared outcome.

        :param Path path: Ignored.
        :returns: The report.
        :rtype: ChooseReport
        :raises TuneError: When one was prepared.
        """
        del path
        if isinstance(report, TuneError):
            raise report
        return report

    tools = replace(unavailable_tools(), choose=tool)
    buffer = io.StringIO()
    choose_command(tools, FILE, Console(file=buffer, width=120))
    return buffer.getvalue()


def test_choose_prints_best_point_with_predictions_and_gain() -> None:
    """
    A BEST outcome prints the setting, the predictions and the gain.

    :returns: Nothing. Passes when the flags, the context, the predicted
        values with their intervals, the gain and the noise bar appear.
    :rtype: None
    """
    out = run_choose(report_of())
    assert "--cache-type-k q8_0" in out
    assert "context 8192" in out
    assert "120.00 (115.00 to 125.00)" in out
    assert "+20.00" in out
    assert "noise bar 2.50" in out


def test_choose_marks_a_tight_candidate() -> None:
    """
    A candidate whose interval crosses a limit is called tight.

    :returns: Nothing. Passes when "tight" appears only for a tight one.
    :rtype: None
    """
    assert "tight" in run_choose(report_of(best_choice(tight=True)))
    assert "tight" not in run_choose(report_of())


def test_choose_prints_the_baseline() -> None:
    """
    The baseline measured values are printed.

    :returns: Nothing. Passes when both baseline values appear.
    :rtype: None
    """
    out = run_choose(report_of())
    assert "gen_tps 100.00" in out
    assert "vram_mb 7500.00" in out


def test_choose_prints_warnings() -> None:
    """
    The choice warnings are printed one per line.

    :returns: Nothing. Passes when the warning text appears.
    :rtype: None
    """
    assert "edge of the range" in run_choose(report_of())


def test_choose_no_gain_keeps_the_current_setting() -> None:
    """
    A NO_GAIN outcome says to keep the setting and shows no best point.

    :returns: Nothing. Passes when the line says there is no
        distinguishable gain and the best-point setting is absent.
    :rtype: None
    """
    choice = Choice(ChoiceOutcome.NO_GAIN, None, None, 2.5, ())
    out = run_choose(replace(report_of(choice), setting=None))
    assert "no distinguishable gain, keep the current setting" in out
    assert "--batch-size" not in out


def test_choose_none_feasible_names_the_limits() -> None:
    """
    A NONE_FEASIBLE outcome says no candidate meets every limit.

    :returns: Nothing. Passes when the message appears.
    :rtype: None
    """
    choice = Choice(ChoiceOutcome.NONE_FEASIBLE, None, None, None, ())
    out = run_choose(replace(report_of(choice), setting=None))
    assert "no candidate meets every limit" in out


def test_choose_pareto_is_flagged_measured_not_modeled() -> None:
    """
    The Pareto listing is labelled and shows the limit status.

    :returns: Nothing. Passes when the label appears, both points are
        listed with their means, and the one outside the limits says so.
    :rtype: None
    """
    out = run_choose(report_of())
    assert "measured, not modeled" in out
    assert "118.00" in out
    assert "95.00" in out
    assert "outside limits" in out


def test_choose_prints_unavailable_for_a_missing_measurement() -> None:
    """
    A response that no run measured prints "unavailable", never 0.

    :returns: Nothing. Passes when the vram column shows "unavailable"
        for points without it, and no zero value is invented.
    :rtype: None
    """
    out = run_choose(report_of())
    assert "unavailable" in out
    assert not re.search(r"(?<![\d.])0\.00", out)


def test_choose_calls_the_result_a_hint() -> None:
    """
    The output closes with the reminder to confirm.

    :returns: Nothing. Passes when the line calls the result a hint, not
        proof, and names `tune confirm`.
    :rtype: None
    """
    out = run_choose(report_of())
    assert "a hint, not proof" in out
    assert "crisol tune confirm" in out


def test_choose_error_exits_with_the_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    A `TuneError` becomes an error line and exit code 1.

    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: Nothing. Passes when the exit code is 1 and the message is
        on standard error.
    :rtype: None
    """
    with pytest.raises(typer.Exit) as raised:
        run_choose(TuneError("no baseline runs"))
    assert raised.value.exit_code == 1
    assert "no baseline runs" in capsys.readouterr().err
