"""`crisol tune report`: effects, interactions and curvature, read only.

The command function takes the tune tools, the experiment file and the
console. The `tune` group (integration) builds the tools and wraps this
function in a Typer command. It never writes.

The file is ordered constants, functions.
"""

from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from crisol.application.tuning.tools import (
    AnalysisReport,
    ResponseAnalysis,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import (
    Coefficient,
    CurvatureTest,
    Residuals,
)
from crisol.entrypoints.cli.common import exit_with_error

MISSING = "-"
HIDDEN_TERMS = ("intercept", "block")
INTERACTION_MARK = "*"
ROMAN = {2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII"}
EFFECT_HEADERS = ("term", "effect", "t", "status", "mixed with")


def report_command(tools: TuneTools, path: Path, console: Console) -> None:
    """
    Print the effects, interactions and curvature of every response.

    :param TuneTools tools: The tune tools; `report` does the work.
    :param Path path: The experiment file.
    :param Console console: Where output goes.
    :returns: Nothing. Prints the report. On a `TuneError` writes the
        message to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the report cannot be built.
    """
    try:
        report = tools.report(path)
    except TuneError as error:
        exit_with_error(str(error))
    print_line(console, header_text(report))
    for item in report.analyses:
        print_response(console, item)
    print_closing(console, report)


def header_text(report: AnalysisReport) -> str:
    """
    Write the line that opens the report.

    :param AnalysisReport report: The report.
    :returns: The experiment, the resolution and the run count.
    :rtype: str
    """
    if report.resolution is None:
        design = "full design"
    else:
        design = f"resolution {ROMAN.get(report.resolution, '?')}"
    return (
        f"Experiment {report.experiment}: {design}, "
        f"{report.runs_used} runs used."
    )


def print_response(console: Console, item: ResponseAnalysis) -> None:
    """
    Print the tables of one response.

    :param Console console: Where output goes.
    :param ResponseAnalysis item: The analysis.
    :returns: Nothing.
    :rtype: None
    """
    terms = shown_terms(item)
    mains = [c for c in terms if INTERACTION_MARK not in c.term]
    pairs = [c for c in terms if INTERACTION_MARK in c.term]
    print_line(console, "")
    print_line(console, item.model.response)
    print_effects(console, "Main effects", mains)
    print_effects(console, "Interactions", pairs)
    print_line(console, curvature_text(item.curvature))
    print_line(console, residuals_text(item.residuals))


def shown_terms(item: ResponseAnalysis) -> list[Coefficient]:
    """
    Pick the coefficients that are effects of factors.

    :param ResponseAnalysis item: The analysis.
    :returns: Every coefficient but the intercept and the block.
    :rtype: list[Coefficient]
    """
    return [
        coefficient
        for coefficient in item.model.coefficients
        if coefficient.term not in HIDDEN_TERMS
    ]


def print_effects(
    console: Console, title: str, terms: Sequence[Coefficient]
) -> None:
    """
    Print one table of effects.

    :param Console console: Where output goes.
    :param str title: The heading.
    :param Sequence[Coefficient] terms: The rows; none prints a dash.
    :returns: Nothing.
    :rtype: None
    """
    print_line(console, title)
    if not terms:
        print_line(console, f"  {MISSING}")
        return
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 2))
    for position, header in enumerate(EFFECT_HEADERS):
        table.add_column(
            header, justify="left" if position in (0, 3, 4) else "right"
        )
    for coefficient in terms:
        table.add_row(*effect_cells(coefficient))
    console.print(table)


def effect_cells(coefficient: Coefficient) -> tuple[str, ...]:
    """
    Write the cells of one effect row.

    :param Coefficient coefficient: The term.
    :returns: The term, the effect (twice the coefficient), the t ratio,
        whether it is kept, and the labels it is mixed with.
    :rtype: tuple[str, ...]
    """
    t_ratio = coefficient.t_ratio
    return (
        coefficient.term,
        f"{coefficient.estimate * 2:+.2f}",
        MISSING if t_ratio is None else f"{t_ratio:.1f}",
        "kept" if coefficient.kept else "below noise",
        ", ".join(coefficient.aliases) or MISSING,
    )


def curvature_text(curvature: CurvatureTest | None) -> str:
    """
    Write the curvature line.

    :param CurvatureTest | None curvature: The test, or None.
    :returns: A line that says whether curvature was found.
    :rtype: str
    """
    if curvature is None:
        return "Curvature: not tested (no center points)."
    verdict = (
        "curvature detected"
        if curvature.significant
        else "no curvature detected"
    )
    return (
        f"Curvature: {verdict} (centers {curvature.center_mean:.2f}, "
        f"corners {curvature.corner_mean:.2f}, difference "
        f"{curvature.difference:+.2f})."
    )


def residuals_text(residuals: Residuals | None) -> str:
    """
    Write the line on residuals against run order.

    :param Residuals | None residuals: The residuals, or None.
    :returns: The slope and whether a drift was detected, or a line that
        says there are too few runs.
    :rtype: str
    """
    if residuals is None:
        return "Residuals against run order: too few runs to show."
    verdict = "drift detected" if residuals.drift else "no drift"
    return (
        "Residuals against run order: slope "
        f"{residuals.slope:+.2f} per run, {verdict}."
    )


def print_closing(console: Console, report: AnalysisReport) -> None:
    """
    Print the excluded runs, the service notes and the reminder.

    :param Console console: Where output goes.
    :param AnalysisReport report: The report.
    :returns: Nothing.
    :rtype: None
    """
    print_line(console, "")
    if report.runs_excluded:
        print_line(
            console, f"{report.runs_excluded} failed or dirty runs excluded."
        )
    for note in report.notes:
        print_line(console, f"Note: {note}")
    print_line(
        console,
        "A short run is a hint, not proof: confirm the best point with "
        "`crisol tune confirm` before applying it.",
    )


def print_line(console: Console, text: str) -> None:
    """
    Print one line without wrapping or markup.

    :param Console console: Where output goes.
    :param str text: The text.
    :returns: Nothing.
    :rtype: None
    """
    console.print(text, markup=False, highlight=False, soft_wrap=True)
