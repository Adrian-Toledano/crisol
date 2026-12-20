"""`crisol tune noise`: how much the baseline varies, and what that hides.

The command runs the unchanged baseline several times through the tune
tools and prints, for each response, the mean, the spread and the smallest
effect the design can see. An effect smaller than that cannot be told from
noise. It asks first, like `tune run`.

The file is ordered functions only.
"""

from pathlib import Path

from rich.console import Console

from crisol.application.tuning.tools import (
    NoiseReport,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import Repeatability
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.tune_run import (
    ask_to_go_on,
    print_record,
    say,
)


def noise_command(
    console: Console,
    tools: TuneTools,
    path: Path,
    *,
    yes: bool = False,
) -> None:
    """
    Run the repeatability baseline after asking, then print the spread.

    :param Console console: Where output goes.
    :param TuneTools tools: The tune tools.
    :param Path path: The experiment file.
    :param bool yes: Skip the question; needed without a terminal.
    :returns: Nothing. Prints one line per run and one per response.
    :rtype: None
    :raises typer.Exit: With code 1 on a `TuneError`, or when a question
        is needed but standard input is not a terminal.
    """
    try:
        run_noise(console, tools, path, yes)
    except TuneError as error:
        exit_with_error(str(error))


def run_noise(
    console: Console, tools: TuneTools, path: Path, yes: bool
) -> None:
    """
    Estimate, ask when runs are missing, run and print the report.

    :param Console console: Where output goes.
    :param TuneTools tools: The tune tools.
    :param Path path: The experiment file.
    :param bool yes: Skip the question.
    :returns: Nothing.
    :rtype: None
    :raises TuneError: If a tool fails.
    """
    estimate = tools.estimate_noise(path)
    if estimate.runs > 0 and not ask_to_go_on(
        console, noise_notice(estimate), yes
    ):
        return
    report = tools.run_noise(
        path, lambda record: print_record(console, record, estimate.responses)
    )
    print_report(console, report)


def noise_notice(estimate: RunEstimate) -> str:
    """
    Describe the length of the noise run and the condition on the GPU.

    :param RunEstimate estimate: The runs and minutes.
    :returns: The text shown before the question.
    :rtype: str
    """
    return (
        f"This will run the baseline {estimate.runs} times, about "
        f"{estimate.minutes:.0f} minutes, restarting the server each "
        "time. The GPU must be free: close games, video and other "
        "programs that use it, or the measurements are not valid."
    )


def print_report(console: Console, report: NoiseReport) -> None:
    """
    Print the spread of each response and what it means.

    :param Console console: Where output goes.
    :param NoiseReport report: The report.
    :returns: Nothing.
    :rtype: None
    """
    say(console, f"baseline repeated {report.runs} times")
    for item in report.repeatability:
        say(console, response_line(item))
    measured = {item.response for item in report.repeatability}
    for name in report.responses:
        if name not in measured:
            say(console, f"{name}: unavailable")
    say(
        console,
        "effects smaller than these cannot be told from noise; an "
        "unavailable response was not measured twice.",
    )


def response_line(item: Repeatability) -> str:
    """
    Describe the spread of one response on one line.

    :param Repeatability item: The statistics.
    :returns: Text such as "gen_tps: mean 40, sd 1, cv 2.5% over 5 runs;
        smallest visible effect 2.8 (7.0% of the mean)"; the percent is
        left out when the mean is zero.
    :rtype: str
    """
    effect = f"{item.smallest_visible_effect:g}"
    if item.mean != 0:
        percent = abs(item.smallest_visible_effect / item.mean) * 100
        effect += f" ({percent:.1f}% of the mean)"
    return (
        f"{item.response}: mean {item.mean:g}, sd {item.sd:g}, "
        f"cv {item.cv_pct:.1f}% over {item.runs} runs; "
        f"smallest visible effect {effect}"
    )
