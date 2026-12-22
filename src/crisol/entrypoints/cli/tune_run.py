"""`crisol tune run`: run one block of an experiment, asking first.

The command works on a `TuneTools` bundle, so it does not know how a run
is done. It asks the tools how long the block will take, says the GPU must
be free, asks (or refuses when there is no terminal and no `--yes`, as
`bench eval` does), then runs the block and prints one line per run.

The file is ordered constants, classes, then functions.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    BlockResult,
    RunEstimate,
    StopReason,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import RunRecord, RunStatus
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.tune_estimates import estimate_lines

STOP_TEXT = {
    StopReason.INTERRUPTED: (
        "interrupted (Ctrl-C), the run in progress was not recorded"
    ),
    StopReason.TIME_BUDGET: "the time budget ran out",
}


@dataclass(frozen=True, slots=True)
class RunOptions:
    """
    What the user asked of one `tune run`.

    :ivar bool yes: Whether to skip the question.
    :ivar int | None block: The block, or None for the next one.
    :ivar float | None max_minutes: The time budget, or None.
    """

    yes: bool
    block: int | None
    max_minutes: float | None


def run_command(
    console: Console,
    tools: TuneTools,
    path: Path,
    *,
    yes: bool = False,
    block: int | None = None,
    max_minutes: float | None = None,
) -> None:
    """
    Run the next block of the experiment after asking.

    :param Console console: Where output goes.
    :param TuneTools tools: The tune tools.
    :param Path path: The experiment file.
    :param bool yes: Skip the question; needed without a terminal.
    :param int | None block: The block to run, or None for the next one
        with runs left.
    :param float | None max_minutes: Stop starting runs after this many
        minutes, or None for no limit.
    :returns: Nothing. Prints the notice, one line per run and a summary.
    :rtype: None
    :raises typer.Exit: With code 1 on a `TuneError`, or when a question
        is needed but standard input is not a terminal.
    """
    options = RunOptions(yes, block, max_minutes)
    try:
        run_block(console, tools, path, options)
    except TuneError as error:
        exit_with_error(str(error))


def run_block(
    console: Console, tools: TuneTools, path: Path, options: RunOptions
) -> None:
    """
    Estimate, ask, run and summarize.

    :param Console console: Where output goes.
    :param TuneTools tools: The tune tools.
    :param Path path: The experiment file.
    :param RunOptions options: What was asked.
    :returns: Nothing.
    :rtype: None
    :raises TuneError: If a tool fails.
    """
    estimate = tools.estimate_run(path, options.block)
    if estimate.runs == 0:
        say(console, "nothing left to run in this block")
        return
    if not confirmed(console, estimate, options):
        return
    result = tools.run_block(
        path,
        options.block,
        options.max_minutes,
        lambda record: print_record(console, record, estimate.responses),
    )
    if result.feasibility is not None:
        say(console, feasibility_text(result.feasibility))
    say(console, summary(result))
    for line in estimate_lines(tools, path):
        say(console, line)


def feasibility_text(record: RunRecord) -> str:
    """
    Name the run that checked the worst corner of the design.

    :param RunRecord record: The run.
    :returns: Text such as "worst corner checked first: run 3 ok".
    :rtype: str
    """
    return (
        f"worst corner checked first: run {record.planned.order} "
        f"{record.status.value}"
    )


def confirmed(
    console: Console, estimate: RunEstimate, options: RunOptions
) -> bool:
    """
    Say what will happen and ask, unless `--yes` was given.

    :param Console console: Where output goes.
    :param RunEstimate estimate: The runs and minutes.
    :param RunOptions options: What was asked.
    :returns: True to go on; False when the user declined.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but standard
        input is not a terminal.
    """
    return ask_to_go_on(
        console, run_notice(estimate, options.max_minutes), options.yes
    )


def ask_to_go_on(console: Console, notice: str, yes: bool) -> bool:
    """
    Show a notice and ask, unless `--yes` was given.

    :param Console console: Where output goes.
    :param str notice: What will happen, shown before the question.
    :param bool yes: Skip the question.
    :returns: True to go on; False when the user declined.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but standard
        input is not a terminal.
    """
    if not yes and not stdin_is_tty():
        exit_with_error(
            "this run asks first, but there is no terminal; add --yes "
            "to run it anyway."
        )
    say(console, notice)
    if yes or typer.confirm("Run it?", default=False):
        return True
    say(console, "nothing was run")
    return False


def run_notice(estimate: RunEstimate, max_minutes: float | None) -> str:
    """
    Describe the length of the run and the condition on the GPU.

    :param RunEstimate estimate: The runs and minutes.
    :param float | None max_minutes: The time budget, or None.
    :returns: The text shown before the question.
    :rtype: str
    """
    where = "" if estimate.block is None else f" of block {estimate.block}"
    text = (
        f"This will run {estimate.runs} runs{where}, about "
        f"{estimate.minutes:.0f} minutes. The GPU must be free: close "
        "games, video and other programs that use it, or the "
        "measurements are not valid."
    )
    if max_minutes is not None:
        text += (
            f" It starts no new run after {max_minutes:g} minutes; the "
            "run in progress finishes."
        )
    return text


def summary(result: BlockResult) -> str:
    """
    Say how the block call ended and how to go on.

    :param BlockResult result: What the call did.
    :returns: One text: the count of runs recorded, and for a block not
        finished the reason, the runs left and how to resume.
    :rtype: str
    """
    recorded = f"{len(result.done)} runs recorded"
    if result.stopped_by is StopReason.FINISHED:
        return f"block {result.block} is done: {recorded}"
    return (
        f"{recorded}; {STOP_TEXT[result.stopped_by]}; {result.remaining} "
        f"runs left in block {result.block}; run the same command to "
        "resume"
    )


def say(console: Console, text: str) -> None:
    """
    Print one plain line: no markup, no wrapping.

    :param Console console: Where output goes.
    :param str text: The line.
    :returns: Nothing.
    :rtype: None
    """
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def stdin_is_tty() -> bool:
    """
    Tell whether standard input is a terminal.

    :returns: True when somebody can answer a question.
    :rtype: bool
    """
    return sys.stdin.isatty()


def print_record(
    console: Console, record: RunRecord, expected: tuple[str, ...] = ()
) -> None:
    """
    Print the line of one finished run.

    :param Console console: Where output goes.
    :param RunRecord record: The run.
    :param tuple[str, ...] expected: The responses the experiment asked
        for.
    :returns: Nothing. Prints one line.
    :rtype: None
    """
    say(console, record_line(record, expected))


def record_line(record: RunRecord, expected: tuple[str, ...] = ()) -> str:
    """
    Describe one run on one line.

    :param RunRecord record: The run.
    :param tuple[str, ...] expected: The responses the experiment asked
        for, in that order.
    :returns: Text such as "  run 3 ok: gen_tps 42.5, power_w
        unavailable"; a failed run shows its error. A response that was
        asked for and not measured is "unavailable", never a number; a
        measured one that was not asked for follows the others.
    :rtype: str
    """
    head = f"  run {record.planned.order} {record.status.value}"
    if record.status is not RunStatus.OK and record.error:
        return f"{head}: {record.error}"
    measured = dict(record.responses)
    names = [*expected, *(n for n in measured if n not in expected)]
    values = ", ".join(value_text(name, measured) for name in names)
    note = f" ({record.error})" if record.error else ""
    return f"{head}: {values}{note}"


def value_text(name: str, measured: dict[str, float]) -> str:
    """
    Write one response of a run.

    :param str name: The response name.
    :param dict[str, float] measured: What the run measured.
    :returns: `name value`, or `name unavailable` when it has no value.
    :rtype: str
    """
    if name not in measured:
        return f"{name} unavailable"
    return f"{name} {measured[name]:g}"
