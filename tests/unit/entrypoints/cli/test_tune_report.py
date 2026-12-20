"""Tests for `crisol tune report`.

They drive the command function with a hand-made `TuneTools`; no model,
GPU or file is involved.

The file is ordered constants, functions, then tests.
"""

import io
from dataclasses import replace
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    AnalysisReport,
    ResponseAnalysis,
    TuneError,
    unavailable_tools,
)
from crisol.domain.tuning_runs import (
    Coefficient,
    CurvatureTest,
    FittedModel,
)
from crisol.entrypoints.cli.tune_report import report_command

FILE = Path("experiment.yaml")


def coefficient(
    term: str,
    estimate: float,
    t_ratio: float | None = 5.0,
    kept: bool = True,
    aliases: tuple[str, ...] = (),
) -> Coefficient:
    """
    Build one coefficient.

    :param str term: The term name.
    :param float estimate: The coefficient.
    :param float | None t_ratio: Its t ratio.
    :param bool kept: Whether the term stays in the model.
    :param tuple[str, ...] aliases: Mixed-with labels.
    :returns: The coefficient.
    :rtype: Coefficient
    """
    return Coefficient(
        term=term,
        estimate=estimate,
        std_error=None if t_ratio is None else estimate / t_ratio,
        t_ratio=t_ratio,
        kept=kept,
        aliases=aliases,
    )


def analysis(
    response: str = "gen_tps",
    curvature: CurvatureTest | None = None,
) -> ResponseAnalysis:
    """
    Build the analysis of one response.

    :param str response: The response name.
    :param CurvatureTest | None curvature: The curvature test, if any.
    :returns: The analysis, without residuals.
    :rtype: ResponseAnalysis
    """
    model = FittedModel(
        response=response,
        coefficients=(
            coefficient("intercept", 100.0),
            coefficient("block", 0.5, kept=False),
            coefficient("ctx", -3.0, aliases=("batch*kv",)),
            coefficient("kv", 4.25, t_ratio=None, kept=False),
            coefficient("ctx*kv", 1.5),
        ),
        pure_error_sd=1.0,
        pure_error_df=3,
        residual_df=2,
        run_count=12,
        effect_bar=0.8,
    )
    return ResponseAnalysis(model=model, curvature=curvature, residuals=None)


def report_of(*analyses: ResponseAnalysis) -> AnalysisReport:
    """
    Build a report around some analyses.

    :param ResponseAnalysis analyses: The analyses.
    :returns: The report.
    :rtype: AnalysisReport
    """
    return AnalysisReport(
        experiment="ctx-kv-batch",
        resolution=4,
        runs_used=12,
        runs_excluded=0,
        analyses=analyses,
        notes=(),
    )


def run_report(report: AnalysisReport | TuneError) -> str:
    """
    Run the command with a tool that returns or raises.

    :param AnalysisReport | TuneError report: What the tool does.
    :returns: Everything printed to the console.
    :rtype: str
    """

    def tool(path: Path) -> AnalysisReport:
        """
        Return or raise the prepared outcome.

        :param Path path: Ignored.
        :returns: The report.
        :rtype: AnalysisReport
        :raises TuneError: When one was prepared.
        """
        del path
        if isinstance(report, TuneError):
            raise report
        return report

    tools = replace(unavailable_tools(), report=tool)
    buffer = io.StringIO()
    report_command(tools, FILE, Console(file=buffer, width=120))
    return buffer.getvalue()


def test_report_prints_header_and_effect_rows() -> None:
    """
    The header names the experiment and the effect table lists main terms.

    :returns: Nothing. Passes when the experiment, the resolution, the run
        count, the response and the effect of a main term (twice its
        coefficient) are printed, and the intercept and block are not.
    :rtype: None
    """
    out = run_report(report_of(analysis()))
    assert "ctx-kv-batch" in out
    assert "resolution IV" in out
    assert "12 runs used" in out
    assert "gen_tps" in out
    assert "-6.00" in out
    assert "intercept" not in out
    assert "block" not in out


def test_report_lists_interactions_apart_from_main_effects() -> None:
    """
    Interaction terms get their own table after the main effects.

    :returns: Nothing. Passes when the interaction heading comes after the
        main-effects heading and the interaction row is below it.
    :rtype: None
    """
    out = run_report(report_of(analysis()))
    assert out.index("Main effects") < out.index("Interactions")
    assert out.index("Interactions") < out.index("ctx*kv")


def test_report_marks_dropped_terms_and_shows_aliases() -> None:
    """
    A term under the noise bar is marked, and aliases are written out.

    :returns: Nothing. Passes when the kv row says it is below the noise
        bar, its missing t ratio prints as a dash, and the ctx row shows
        its alias.
    :rtype: None
    """
    out = run_report(report_of(analysis()))
    lines = out.splitlines()
    kv_row = next(line for line in lines if line.lstrip().startswith("kv"))
    assert "noise" in kv_row
    assert "-" in kv_row
    assert "batch*kv" in out


def test_report_prints_curvature_when_tested() -> None:
    """
    The curvature table shows the means and whether curvature was found.

    :returns: Nothing. Passes when a significant test says curvature was
        detected, and a response without a test says none was run.
    :rtype: None
    """
    curved = CurvatureTest(
        response="gen_tps",
        center_mean=90.0,
        corner_mean=100.0,
        difference=-10.0,
        t_ratio=4.0,
        significant=True,
        approximate=False,
    )
    detected = run_report(report_of(analysis(curvature=curved)))
    assert "curvature detected" in detected
    assert "no center points" in run_report(report_of(analysis()))


def test_report_error_exits_with_the_message(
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
        run_report(TuneError("no usable runs yet"))
    assert raised.value.exit_code == 1
    assert "no usable runs yet" in capsys.readouterr().err
