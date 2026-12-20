"""`crisol tune plan`: print the design of an experiment file, run nothing.

The command callback that builds the real `TuneTools` is registered by
`tune.py` (integration); this module holds what it calls, `show_plan`,
which takes the tools so tests can pass hand-made ones.

The file is ordered constants, then functions.
"""

from collections import Counter
from pathlib import Path

import typer

from crisol.application.tuning.tools import PlanReport, TuneError, TuneTools
from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunKind
from crisol.entrypoints.cli.common import exit_with_error

ROMAN = {3: "III", 4: "IV", 5: "V"}
MINUTES_PER_HOUR = 60


def show_plan(tools: TuneTools, file: Path) -> None:
    """
    Print the design of the experiment file.

    :param TuneTools tools: The tools; only `plan` is called.
    :param Path file: The experiment file.
    :returns: Nothing. Prints the design; when the tool raises `TuneError`
        writes `error: <message>` to standard error and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on a `TuneError`.
    """
    try:
        report = tools.plan(file)
    except TuneError as error:
        exit_with_error(str(error))
    for line in plan_lines(report):
        typer.echo(line)


def plan_lines(report: PlanReport) -> list[str]:
    """
    Write the whole plan, one line each.

    :param PlanReport report: What the tool returned.
    :returns: The lines, in print order.
    :rtype: list[str]
    """
    plan = report.plan
    lines = [
        f"experiment {report.experiment} on {report.model}",
        f"{count(len(plan.runs), 'run')} in "
        f"{count(plan.blocks, 'block')}, {resolution_text(plan)}",
    ]
    lines.extend(block_lines(plan))
    lines.extend(alias_lines(plan))
    lines.extend(section("invalid corners", report.invalid_corners))
    lines.extend(section("warnings", report.warnings))
    lines.extend(leftover_lines(report))
    lines.extend(progress_lines(report))
    return lines


def count(number: int, word: str) -> str:
    """
    Write a count with its noun, plural when not one.

    :param int number: The count.
    :param str word: The singular noun.
    :returns: Text such as `1 run` or `2 runs`.
    :rtype: str
    """
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def resolution_text(plan: DesignPlan) -> str:
    """
    Say how much of the full design the plan covers.

    :param DesignPlan plan: The design.
    :returns: `full design` or `resolution III`, `IV` or `V`.
    :rtype: str
    """
    if plan.resolution is None:
        return "full design"
    return f"resolution {ROMAN.get(plan.resolution, plan.resolution)}"


def block_lines(plan: DesignPlan) -> list[str]:
    """
    Write one line per block with its run count and kinds.

    :param DesignPlan plan: The design.
    :returns: Lines such as `block 1: 2 runs (1 corner, 1 center)`.
    :rtype: list[str]
    """
    lines = []
    for block in range(1, plan.blocks + 1):
        runs = [run for run in plan.runs if run.block == block]
        lines.append(
            f"  block {block}: {count(len(runs), 'run')} ({kinds_text(runs)})"
        )
    return lines


def kinds_text(runs: list[PlannedRun]) -> str:
    """
    Count the runs by kind, in the order of `RunKind`.

    :param list[PlannedRun] runs: The runs of one block.
    :returns: Text such as `1 corner, 1 center`.
    :rtype: str
    """
    kinds = Counter(run.kind for run in runs)
    return ", ".join(
        f"{kinds[kind]} {kind.value}" for kind in RunKind if kinds[kind]
    )


def alias_lines(plan: DesignPlan) -> list[str]:
    """
    Write the effects that are mixed with others.

    :param DesignPlan plan: The design.
    :returns: A heading and one line per aliased effect, or nothing.
    :rtype: list[str]
    """
    mixed = [group for group in plan.aliases if group.aliased_with]
    if not mixed:
        return []
    lines = ["aliased effects (cannot be told apart):"]
    for group in mixed:
        others = " = ".join(group.aliased_with)
        lines.append(f"  {group.effect} = {others}")
    return lines


def section(title: str, items: tuple[str, ...]) -> list[str]:
    """
    Write a titled list, or nothing when it is empty.

    :param str title: The heading.
    :param tuple[str, ...] items: The lines.
    :returns: The heading and the indented items, or an empty list.
    :rtype: list[str]
    """
    if not items:
        return []
    return [f"{title}:", *(f"  {item}" for item in items)]


def leftover_lines(report: PlanReport) -> list[str]:
    """
    Write the scratch preset a crash left, if any.

    :param PlanReport report: What the tool returned.
    :returns: One line, or nothing.
    :rtype: list[str]
    """
    if report.leftover_preset is None:
        return []
    return [
        f"leftover scratch preset from a crash: {report.leftover_preset} "
        "(removed at the next run)"
    ]


def progress_lines(report: PlanReport) -> list[str]:
    """
    Write the time estimate, the runs done and where results live.

    :param PlanReport report: What the tool returned.
    :returns: Three lines.
    :rtype: list[str]
    """
    total = len(report.plan.runs)
    return [
        f"estimated time: {minutes_text(report.minutes_estimate)}",
        f"{report.runs_done} of {total} runs done",
        f"results: {report.results_dir}",
    ]


def minutes_text(minutes: float) -> str:
    """
    Write minutes as whole minutes, with hours from one hour up.

    :param float minutes: The time in minutes.
    :returns: Text such as `40 min` or `1 h 25 min`.
    :rtype: str
    """
    whole = round(minutes)
    hours, rest = divmod(whole, MINUTES_PER_HOUR)
    if hours == 0:
        return f"{rest} min"
    return f"{hours} h {rest} min"
