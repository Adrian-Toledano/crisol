"""`crisol tune choose`: the best point, the limits and the Pareto listing.

The command function takes the tune tools, the experiment file and the
console. The `tune` group (integration) builds the tools and wraps this
function in a Typer command. It never writes. A response that no run
measured (power and energy can be missing) prints "unavailable", never 0.

The file is ordered constants, functions.
"""

from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from crisol.application.tuning.tools import (
    ChooseReport,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    MeasuredPoint,
)
from crisol.entrypoints.cli.common import exit_with_error

UNAVAILABLE = "unavailable"
NO_GAIN_TEXT = "no distinguishable gain, keep the current setting"
NONE_FEASIBLE_TEXT = "no candidate meets every limit"


def choose_command(tools: TuneTools, path: Path, console: Console) -> None:
    """
    Print the best point, the limits and the Pareto listing.

    :param TuneTools tools: The tune tools; `choose` does the work.
    :param Path path: The experiment file.
    :param Console console: Where output goes.
    :returns: Nothing. Prints the conclusion; writes no file. On a
        `TuneError` writes the message to standard error and exits with
        code 1.
    :rtype: None
    :raises typer.Exit: With code 1 when the choice cannot be made.
    """
    try:
        report = tools.choose(path)
    except TuneError as error:
        exit_with_error(str(error))
    print_line(console, f"Experiment {report.experiment}.")
    print_line(console, baseline_text(report))
    print_conclusion(console, report)
    print_pareto(console, report)
    print_line(console, "")
    print_line(
        console,
        "A short run is a hint, not proof: run `crisol tune confirm` to "
        "check the best point before applying it.",
    )


def response_names(report: ChooseReport) -> tuple[str, ...]:
    """
    List every response the report mentions, in first-seen order.

    :param ChooseReport report: The report.
    :returns: The names the experiment asked for, then those from the
        baseline, the predictions and the measured points.
    :rtype: tuple[str, ...]
    """
    names = [*report.responses, *(name for name, _ in report.baseline)]
    candidate = report.choice.candidate
    if candidate is not None:
        names += [p.response for p in candidate.predictions]
    for found in report.pareto:
        names += [name for name, _ in found.means]
    return tuple(dict.fromkeys(names))


def value_text(value: float | None) -> str:
    """
    Write a measured value.

    :param float | None value: The value, or None when not measured.
    :returns: Two decimals, or "unavailable".
    :rtype: str
    """
    return UNAVAILABLE if value is None else f"{value:.2f}"


def baseline_text(report: ChooseReport) -> str:
    """
    Write the baseline line.

    :param ChooseReport report: The report.
    :returns: Each response with its measured baseline mean.
    :rtype: str
    """
    values = dict(report.baseline)
    parts = [
        f"{name} {value_text(values.get(name))}"
        for name in response_names(report)
    ]
    return "Baseline (measured): " + ", ".join(parts) + "."


def print_conclusion(console: Console, report: ChooseReport) -> None:
    """
    Print what the choice concluded.

    :param Console console: Where output goes.
    :param ChooseReport report: The report.
    :returns: Nothing.
    :rtype: None
    """
    choice = report.choice
    if choice.outcome is ChoiceOutcome.NO_GAIN:
        print_line(console, f"Result: {NO_GAIN_TEXT}.")
    elif choice.outcome is ChoiceOutcome.NONE_FEASIBLE:
        print_line(console, f"Result: {NONE_FEASIBLE_TEXT}.")
    elif choice.candidate is not None:
        print_best(console, choice, choice.candidate, report.setting)
    for warning in choice.warnings:
        print_line(console, f"Warning: {warning}")


def print_best(
    console: Console,
    choice: Choice,
    candidate: Candidate,
    setting: RunSetting | None,
) -> None:
    """
    Print the best candidate: gain, setting and predictions.

    :param Console console: Where output goes.
    :param Choice choice: The conclusion.
    :param Candidate candidate: The best candidate.
    :param RunSetting | None setting: Its decoded setting.
    :returns: Nothing.
    :rtype: None
    """
    tight = " (tight: an interval crosses a limit)" if candidate.tight else ""
    print_line(console, f"Result: best point predicted{tight}.")
    print_line(console, gain_text(choice))
    if setting is not None:
        print_line(console, setting_text(setting))
    for prediction in candidate.predictions:
        print_line(
            console,
            f"  {prediction.response}: {prediction.value:.2f} "
            f"({prediction.low:.2f} to {prediction.high:.2f})",
        )


def gain_text(choice: Choice) -> str:
    """
    Write the predicted gain next to the noise bar.

    :param Choice choice: The conclusion.
    :returns: The gain line.
    :rtype: str
    """
    gain = UNAVAILABLE if choice.gain is None else f"{choice.gain:+.2f}"
    bar = value_text(choice.noise_bar)
    return f"Predicted gain over the baseline: {gain} (noise bar {bar})."


def setting_text(setting: RunSetting) -> str:
    """
    Write the flags and the context of the best point.

    :param RunSetting setting: The decoded setting.
    :returns: A line with the flags and the context length.
    :rtype: str
    """
    flags = ", ".join(setting.flags) or "no flags changed"
    context = (
        "the model's own"
        if setting.context_length is None
        else str(setting.context_length)
    )
    return f"Setting: {flags}; context {context}."


def print_pareto(console: Console, report: ChooseReport) -> None:
    """
    Print the Pareto listing, flagged as measured only.

    :param Console console: Where output goes.
    :param ChooseReport report: The report.
    :returns: Nothing.
    :rtype: None
    """
    print_line(console, "")
    print_line(console, "Pareto listing (measured, not modeled)")
    if not report.pareto:
        print_line(console, "  none: no point has been measured yet")
        return
    names = response_names(report)
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 2))
    table.add_column("point")
    table.add_column("runs", justify="right")
    for name in names:
        table.add_column(name, justify="right")
    table.add_column("limits")
    for found in report.pareto:
        cells = pareto_cells(
            found, names, report.best_measured, report.factor_names
        )
        table.add_row(*cells)
    console.print(table)


def pareto_cells(
    found: MeasuredPoint,
    names: Sequence[str],
    best: MeasuredPoint | None,
    factors: Sequence[str] = (),
) -> tuple[str, ...]:
    """
    Write the cells of one Pareto row.

    :param MeasuredPoint found: The measured point.
    :param Sequence[str] names: The response columns.
    :param MeasuredPoint | None best: The best measured point.
    :param Sequence[str] factors: The factor names of the coded levels;
        empty prints the levels alone.
    :returns: The coded point (named when `factors` fits it), the run
        count, one value per response and the limit status; the best
        measured point is marked.
    :rtype: tuple[str, ...]
    """
    means = dict(found.means)
    coded = coded_text(found.coded, factors)
    status = "within limits" if found.within_limits else "outside limits"
    if found == best:
        status += ", best measured"
    values = tuple(value_text(means.get(name)) for name in names)
    return (coded, str(found.runs), *values, status)


def coded_text(coded: Sequence[float], factors: Sequence[str]) -> str:
    """
    Write a coded point, with the factor names when they are known.

    :param Sequence[float] coded: The coded levels.
    :param Sequence[str] factors: The factor names; used only when there
        is one per level.
    :returns: Text such as `ctx +1 kv_type -1`, or `+1 -1` without names.
    :rtype: str
    """
    if len(factors) != len(coded):
        return " ".join(f"{level:+g}" for level in coded)
    return " ".join(
        f"{name} {level:+g}"
        for name, level in zip(factors, coded, strict=True)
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
