"""`crisol tune confirm`: the best point and the baseline, then the guard.

The command is a plain function over a `TuneTools` bundle; the tune group
(integration) registers it. It costs GPU time, so it says how long it
takes and that the GPU must be free, asks first and refuses without a
terminal unless `--yes` was given.

The file is ordered constants, then functions.
"""

import sys
from collections.abc import Callable
from pathlib import Path

import typer

from crisol.application.tuning.tools import (
    ConfirmReport,
    GuardOutcome,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import RunRecord
from crisol.entrypoints.cli.common import exit_with_error

type AskFn = Callable[[str], bool]
type TerminalFn = Callable[[], bool]


def confirm_command(
    tools: TuneTools,
    file: Path,
    yes: bool,
    ask: AskFn | None = None,
    is_terminal: TerminalFn | None = None,
) -> None:
    """
    Run the confirmation block and print the verdict.

    :param TuneTools tools: The tune tools.
    :param Path file: The experiment file.
    :param bool yes: Skip the question.
    :param AskFn | None ask: Asks a yes/no question; None asks on the
        terminal.
    :param TerminalFn | None is_terminal: Tells whether somebody can
        answer; None looks at standard input.
    :returns: Nothing. Prints the progress, the verdict and the guard
        counts. A tool problem, a missing terminal without `--yes` or a
        confirmation that did not pass writes a message and exits with
        code 1; declining runs nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on those problems.
    """
    try:
        estimate = tools.estimate_confirm(file)
        if not agreed(estimate, yes, ask or ask_user, is_terminal):
            return
        report = tools.confirm(file, print_progress)
    except TuneError as error:
        exit_with_error(str(error))
    print_report(report)
    if not report.verdict.passed:
        raise typer.Exit(code=1)


def agreed(
    estimate: RunEstimate,
    yes: bool,
    ask: AskFn,
    is_terminal: TerminalFn | None,
) -> bool:
    """
    Say the cost and ask, unless `--yes` was given.

    :param RunEstimate estimate: Runs and minutes.
    :param bool yes: Skip the question.
    :param AskFn ask: Asks a yes/no question.
    :param TerminalFn | None is_terminal: Tells whether somebody can
        answer; None looks at standard input.
    :returns: True to go on; False when the user declined, after saying
        nothing was run.
    :rtype: bool
    :raises typer.Exit: With code 1 when a question is needed but there is
        no terminal.
    """
    if yes:
        return True
    check = is_terminal or stdin_is_tty
    if not check():
        exit_with_error(
            "this confirmation would ask first, but there is no terminal; "
            "add --yes to run it anyway."
        )
    typer.echo(notice(estimate))
    if ask("Run it?"):
        return True
    typer.echo("nothing was run")
    return False


def notice(estimate: RunEstimate) -> str:
    """
    Say what the confirmation costs.

    :param RunEstimate estimate: Runs and minutes.
    :returns: The text shown before the question.
    :rtype: str
    """
    return (
        f"The confirmation runs {estimate.runs} runs, about "
        f"{estimate.minutes:.0f} minutes. The GPU must be free: close "
        "every other program that uses it, and do not use the models "
        "meanwhile."
    )


def ask_user(question: str) -> bool:
    """
    Ask a yes/no question on the terminal; the default is no.

    :param str question: The question, without the `[y/N]` hint.
    :returns: True when the user answered yes.
    :rtype: bool
    """
    return typer.confirm(question, default=False)


def stdin_is_tty() -> bool:
    """
    Tell whether standard input is a terminal.

    :returns: True when somebody can answer a question.
    :rtype: bool
    """
    return sys.stdin.isatty()


def print_progress(record: RunRecord) -> None:
    """
    Print the line of one finished run.

    :param RunRecord record: The run.
    :returns: Nothing. Prints one line.
    :rtype: None
    """
    planned = record.planned
    typer.echo(
        f"run {planned.order} ({planned.kind.value}): "
        f"{record.status.value}, {record.duration_s:.0f} s"
    )


def print_report(report: ConfirmReport) -> None:
    """
    Print the verdict, its failures and the quality guard.

    :param ConfirmReport report: The confirmation.
    :returns: Nothing. Prints the lines.
    :rtype: None
    """
    verdict = report.verdict
    typer.echo("confirmation passed" if verdict.passed else "not passed")
    for failure in verdict.failures:
        typer.echo(f"  - {failure}")
    if report.guard is not None:
        typer.echo(guard_line(report.guard))


def guard_line(guard: GuardOutcome) -> str:
    """
    Describe the quality guard result.

    :param GuardOutcome guard: The outcome.
    :returns: One line with the suite, counts, p-value and the veto.
    :rtype: str
    """
    p_text = "n/a" if guard.p_value is None else f"{guard.p_value:.3f}"
    verdict = "loss found" if guard.loss else "no loss"
    return (
        f"quality guard {guard.suite}: {guard.items} items, "
        f"{guard.better} better, {guard.worse} worse, p {p_text}: {verdict}"
    )
