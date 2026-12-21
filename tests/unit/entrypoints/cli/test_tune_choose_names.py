"""Tests that `crisol tune choose` prints named levels and every response.

The file is ordered constants, functions, then tests.
"""

import io
from dataclasses import replace
from pathlib import Path

from rich.console import Console

from crisol.application.tuning.tools import (
    ChooseReport,
)
from crisol.domain.tuning_runs import (
    Choice,
    ChoiceOutcome,
    MeasuredPoint,
)
from crisol.entrypoints.cli.tune_choose import choose_command
from tests.unit.application.tuning.tool_support import unavailable_tools

FILE = Path("experiment.yaml")
POINT = MeasuredPoint((1.0, -1.0), (("gen_tps", 100.0),), 2, True)


def run_choose(report: ChooseReport) -> str:
    """
    Run the command over a fixed report and capture what it prints.

    :param ChooseReport report: What the choose tool returns.
    :returns: The printed text.
    :rtype: str
    """
    tools = replace(unavailable_tools(), choose=lambda _path: report)
    buffer = io.StringIO()
    console = Console(file=buffer, width=200, force_terminal=False)
    choose_command(tools, FILE, console)
    return buffer.getvalue()


def make_report(**changes: object) -> ChooseReport:
    """
    Build a report with one measured point and no best candidate.

    :param object changes: Fields to replace.
    :returns: The report.
    :rtype: ChooseReport
    """
    base = ChooseReport(
        experiment="exp",
        choice=Choice(ChoiceOutcome.NO_GAIN, None, None, None, ()),
        baseline=(("gen_tps", 90.0),),
        pareto=(POINT,),
        best_measured=POINT,
        setting=None,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_a_pareto_row_names_its_factors() -> None:
    """
    Print each coded level next to its factor name.

    :returns: None. A pass means the row reads `ctx +1 kv_type -1`.
    :rtype: None
    """
    text = run_choose(make_report(factor_names=("ctx", "kv_type")))
    assert "ctx +1 kv_type -1" in text


def test_without_names_the_row_keeps_the_bare_levels() -> None:
    """
    Fall back to the plain coded levels for a report without names.

    :returns: None. A pass means `+1 -1` is printed and no name is.
    :rtype: None
    """
    text = run_choose(make_report())
    assert "+1 -1" in text
    assert "ctx" not in text


def test_a_response_nobody_measured_prints_unavailable() -> None:
    """
    List an expected response that has no data, as unavailable.

    :returns: None. A pass means the column and the baseline name it and
        say unavailable.
    :rtype: None
    """
    text = run_choose(make_report(responses=("gen_tps", "power_w")))
    assert "power_w unavailable" in text
    assert text.count("unavailable") >= 2
