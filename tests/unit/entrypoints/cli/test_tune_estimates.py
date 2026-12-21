"""Tests for the estimate lines printed after `crisol tune run`.

The tools are hand-made fakes that return canned analyses; no test reads
model output.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

from crisol.application.tuning.tools import (
    AnalysisReport,
    ResponseAnalysis,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import Coefficient, FittedModel
from crisol.entrypoints.cli.tune_estimates import estimate_lines
from tests.unit.application.tuning.tool_support import unavailable_tools

EXPERIMENT = Path("exp.yaml")


def make_analysis(
    response: str, bar: float | None, runs: int = 8
) -> ResponseAnalysis:
    """
    Build the analysis of one response with two main effects.

    :param str response: The response name.
    :param float | None bar: The effect bar, or None.
    :param int runs: The runs fitted.
    :returns: The analysis, with an intercept, a block and two effects.
    :rtype: ResponseAnalysis
    """
    coefficients = (
        Coefficient("intercept", 40.0, 0.1, 400.0, True),
        Coefficient("block", 0.5, 0.1, 5.0, True),
        Coefficient("flash_attn", 1.6, 0.2, 8.0, True),
        Coefficient("batch", -0.25, 0.2, -1.2, False),
        Coefficient("flash_attn*batch", 0.1, 0.2, 0.5, False),
    )
    model = FittedModel(response, coefficients, 0.4, 3, 2, runs, bar)
    return ResponseAnalysis(model, None, None)


def tools_with(report: AnalysisReport | TuneError) -> TuneTools:
    """
    Build tools whose report is scripted.

    :param AnalysisReport | TuneError report: What `report` returns, or
        the error it raises.
    :returns: The tools.
    :rtype: TuneTools
    """

    def scripted(path: Path) -> AnalysisReport:
        del path
        if isinstance(report, TuneError):
            raise report
        return report

    return replace(unavailable_tools(), report=scripted)


def test_one_line_per_response_with_effects_and_bar() -> None:
    """
    Check the line of each response.

    :returns: None; a pass means each response has one line that lists the
        main effects (twice the coefficient, signed, no interaction, no
        intercept or block) and the effect bar.
    :rtype: None
    """
    report = AnalysisReport(
        "exp",
        None,
        8,
        0,
        (make_analysis("gen_tps", 1.25), make_analysis("power_w", 2.0)),
        (),
    )
    lines = estimate_lines(tools_with(report), EXPERIMENT)
    assert lines == [
        "estimate gen_tps: flash_attn +3.2, batch -0.5; effect bar 1.25 "
        "(8 runs)",
        "estimate power_w: flash_attn +3.2, batch -0.5; effect bar 2 (8 runs)",
    ]


def test_no_effect_bar_says_no_repeats() -> None:
    """
    Check the line when the design has no repeated runs.

    :returns: None; a pass means the line says the bar is not known
        instead of a number.
    :rtype: None
    """
    report = AnalysisReport(
        "exp", None, 8, 0, (make_analysis("gen_tps", None),), ()
    )
    lines = estimate_lines(tools_with(report), EXPERIMENT)
    assert lines == [
        "estimate gen_tps: flash_attn +3.2, batch -0.5; effect bar "
        "unknown, no repeated runs (8 runs)"
    ]


def test_not_computable_yet_is_one_plain_line() -> None:
    """
    Check that a report error does not fail the command.

    :returns: None; a pass means one line says the estimates are not
        available and gives the reason, and nothing is raised.
    :rtype: None
    """
    error = TuneError("no usable runs yet: run `crisol tune run` first")
    lines = estimate_lines(tools_with(error), EXPERIMENT)
    assert lines == [
        "estimates not available yet: no usable runs yet: run `crisol "
        "tune run` first"
    ]
