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
)
from crisol.domain.tuning_runs import (
    Coefficient,
    CurvatureTest,
    FittedModel,
    Residuals,
)
from crisol.entrypoints.cli.tune_report import report_command
from tests.unit.application.tuning.tool_support import unavailable_tools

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


def report_of(
    *analyses: ResponseAnalysis,
    excluded: int = 0,
    notes: tuple[str, ...] = (),
) -> AnalysisReport:
    """
    Build a report around some analyses.

    :param ResponseAnalysis analyses: The analyses.
    :param int excluded: Runs left out of the fit.
    :param tuple[str, ...] notes: The report notes.
    :returns: The report.
    :rtype: AnalysisReport
    """
    return AnalysisReport(
        experiment="ctx-kv-batch",
        resolution=4,
        runs_used=12,
        runs_excluded=excluded,
        analyses=analyses,
        notes=notes,
    )


def with_residuals(item: ResponseAnalysis, drift: bool) -> ResponseAnalysis:
    """
    Add residuals to an analysis.

    :param ResponseAnalysis item: The analysis.
    :param bool drift: Whether the trend is flagged.
    :returns: A copy with residuals of slope 0.25.
    :rtype: ResponseAnalysis
    """
    residuals = Residuals(
        response=item.model.response,
        points=((1, 0.1), (2, 0.4)),
        slope=0.25,
        drift=drift,
    )
    return replace(item, residuals=residuals)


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


def test_report_says_residuals_show_no_drift() -> None:
    """
    A flat residual trend is reported as no drift, with its slope.

    :returns: Nothing. Passes when the residual line shows the slope and
        says no drift.
    :rtype: None
    """
    item = with_residuals(analysis(), drift=False)
    out = run_report(report_of(item))
    assert "Residuals against run order: slope +0.25 per run" in out
    assert "no drift" in out


def test_report_warns_of_drift() -> None:
    """
    A flagged trend is stated on the residual line of that response.

    :returns: Nothing. Passes when the line says drift was detected and
        not "no drift".
    :rtype: None
    """
    item = with_residuals(analysis(), drift=True)
    out = run_report(report_of(item))
    assert "drift detected" in out
    assert "no drift" not in out


def test_report_says_when_residuals_are_missing() -> None:
    """
    A response with too few runs says residuals were not computed.

    :returns: Nothing. Passes when the line says there are too few runs.
    :rtype: None
    """
    assert "too few runs" in run_report(report_of(analysis()))


def test_report_prints_notes_and_excluded_runs() -> None:
    """
    The service notes and the excluded run count are printed.

    :returns: Nothing. Passes when each note appears and the excluded
        count is stated; with none excluded no such line is printed.
    :rtype: None
    """
    full = run_report(
        report_of(analysis(), excluded=2, notes=("curvature is approximate",))
    )
    assert "2 failed or dirty runs excluded" in full
    assert "curvature is approximate" in full
    assert "excluded" not in run_report(report_of(analysis()))


def test_report_calls_a_short_run_a_hint() -> None:
    """
    The report closes with the reminder that a short run is not proof.

    :returns: Nothing. Passes when the closing line calls the result a hint
        and not proof.
    :rtype: None
    """
    out = run_report(report_of(analysis()))
    assert "a hint, not proof" in out


def squeezed(out: str) -> list[str]:
    """
    Split the output into lines with single spaces.

    :param str out: The console text.
    :returns: The lines, each with runs of spaces reduced to one.
    :rtype: list[str]
    """
    return [" ".join(line.split()) for line in out.splitlines()]


def test_report_effect_rows_are_exact() -> None:
    """
    Each effect cell has its sign, status and alias or dash.

    :returns: Nothing. Passes when a negative effect prints "-6.00", a
        positive one "+8.50", a term with no aliases prints "-" in the
        last cell, and the header row names the five columns.
    :rtype: None
    """
    lines = squeezed(run_report(report_of(analysis())))
    assert "term effect t status mixed with" in lines
    assert "ctx -6.00 5.0 kept batch*kv" in lines
    assert "kv +8.50 - below noise -" in lines
    assert "ctx*kv +3.00 5.0 kept -" in lines


def curvature_of(significant: bool, difference: float) -> CurvatureTest:
    """
    Build a curvature test whose center and corner means differ.

    :param bool significant: Whether the test found curvature.
    :param float difference: The center minus the corner mean.
    :returns: The test; the means are 90 and 100 or 110 and 100.
    :rtype: CurvatureTest
    """
    corner = 100.0
    return CurvatureTest(
        response="gen_tps",
        center_mean=corner + difference,
        corner_mean=corner,
        difference=difference,
        t_ratio=4.0,
        significant=significant,
        approximate=False,
    )


def test_report_curvature_lines_are_exact() -> None:
    """
    The curvature line gives the verdict, both means and the difference.

    :returns: Nothing. Passes when a significant negative difference and
        a non-significant positive one each print their exact line, so the
        verdict and the center and corner order cannot be swapped.
    :rtype: None
    """
    found = run_report(report_of(analysis(curvature=curvature_of(True, -10))))
    clear = run_report(report_of(analysis(curvature=curvature_of(False, 5))))
    assert (
        "Curvature: curvature detected (centers 90.00, corners 100.00, "
        "difference -10.00)." in found
    )
    assert (
        "Curvature: no curvature detected (centers 105.00, corners "
        "100.00, difference +5.00)." in clear
    )
