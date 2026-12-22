"""`crisol perf run`: time the chosen probe groups, asking first.

The command works on a `PerfRunTools` bundle, so it does not know how a
probe is timed. It selects the probes, refuses a GPU probe while other
programs hold GPU memory, says how long the run will take and whether the
GPU must be free, asks (or refuses when there is no terminal and no
`--yes`, as `tune run` does), then runs each probe, saves its row as soon
as it ends and prints one line per probe.

The `perf` group (integration) builds the tools and wraps `run_command`
in a Typer command.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich.console import Console

from crisol.domain.perf import (
    PROBE_GROUPS,
    PerfProbe,
    PerfSummary,
    ProbeGroup,
    ProbeStatus,
)
from crisol.entrypoints.cli.common import exit_with_error, say
from crisol.entrypoints.cli.tune_run import ask_to_go_on

SCRIPT_GROUPS = (ProbeGroup.TOOLING,)


class PerfToolError(Exception):
    """
    A perf tool could not do its job; the message is for the user.
    """


@dataclass(frozen=True, slots=True)
class PerfRunTools:
    """
    What `perf run` needs from the application layer.

    :ivar Callable[[tuple[str, ...]], tuple[PerfProbe, ...]] select: The
        probes of these groups, in run order.
    :ivar Callable[[Sequence[PerfProbe], int | None], float]
        estimate_minutes: The minutes a run of these probes takes with
        this repeat count (None means the tools' own count).
    :ivar Callable[[], str | None] gpu_blocker: Why the GPU is not free
        (for example other programs hold GPU memory), or None when it is.
    :ivar Callable[[PerfProbe, int | None], PerfSummary] run_probe: Time
        one probe; a probe that refuses itself returns status `refused`.
    :ivar Callable[[PerfSummary], None] save: Append one row to
        `perf.csv`.
    """

    select: Callable[[tuple[str, ...]], tuple[PerfProbe, ...]]
    estimate_minutes: Callable[[Sequence[PerfProbe], int | None], float]
    gpu_blocker: Callable[[], str | None]
    run_probe: Callable[[PerfProbe, int | None], PerfSummary]
    save: Callable[[PerfSummary], None]


def run_command(
    console: Console,
    tools: PerfRunTools,
    groups: tuple[str, ...],
    *,
    yes: bool = False,
    repeats: int | None = None,
) -> None:
    """
    Run the chosen probe groups after asking.

    :param Console console: Where output goes.
    :param PerfRunTools tools: The perf tools.
    :param tuple[str, ...] groups: The groups to run; empty means the
        default probes, which need neither the stack nor the GPU.
    :param bool yes: Skip the question; needed without a terminal.
    :param int | None repeats: Measured runs per probe, or None for the
        tools' own count.
    :returns: Nothing. Prints the notice and one line per probe.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad option, a `PerfToolError`, a
        GPU probe while the GPU is not free, a question without a
        terminal, or a probe that was refused.
    """
    check_options(groups, repeats)
    try:
        refused = run_selected(console, tools, groups, yes, repeats)
    except PerfToolError as error:
        exit_with_error(str(error))
    if refused:
        exit_with_error(f"{refused} probes were refused, see above")


def check_options(groups: tuple[str, ...], repeats: int | None) -> None:
    """
    Refuse a group or a repeat count that cannot be used.

    :param tuple[str, ...] groups: The groups asked for.
    :param int | None repeats: The repeat count, or None.
    :returns: Nothing.
    :rtype: None
    :raises typer.Exit: With code 1 on a bad value.
    """
    for group in groups:
        if group in SCRIPT_GROUPS:
            exit_with_error(
                f"the {group} group is timed by `make perf-tooling`, "
                "not by this command"
            )
        if group not in PROBE_GROUPS:
            exit_with_error(f"unknown group {group}; use {PROBE_GROUPS}")
    if repeats is not None and repeats < 1:
        exit_with_error("--repeats must be 1 or greater")


def run_selected(
    console: Console,
    tools: PerfRunTools,
    groups: tuple[str, ...],
    yes: bool,
    repeats: int | None,
) -> int:
    """
    Select, check the GPU, ask and run.

    :param Console console: Where output goes.
    :param PerfRunTools tools: The perf tools.
    :param tuple[str, ...] groups: The groups, already checked; empty
        for the default probes.
    :param bool yes: Skip the question.
    :param int | None repeats: The repeat count, or None.
    :returns: How many probes were refused; zero when none ran.
    :rtype: int
    :raises PerfToolError: If a tool fails.
    :raises typer.Exit: With code 1 when the GPU is not free for a GPU
        probe, or a question is needed without a terminal.
    """
    probes = tools.select(groups)
    if not probes:
        say(console, "no probe in these groups, nothing to run")
        return 0
    require_free_gpu(tools, probes)
    minutes = tools.estimate_minutes(probes, repeats)
    notice = run_notice(probes, minutes, repeats)
    if not ask_to_go_on(console, notice, yes):
        return 0
    return run_probes(console, tools, probes, repeats)


def require_free_gpu(tools: PerfRunTools, probes: Sequence[PerfProbe]) -> None:
    """
    Refuse a run with a GPU probe while the GPU is not free.

    :param PerfRunTools tools: The perf tools.
    :param Sequence[PerfProbe] probes: The probes to run.
    :returns: Nothing; a run with no GPU probe never asks the tools.
    :rtype: None
    :raises typer.Exit: With code 1, naming the reason.
    """
    if not any(probe.needs_gpu for probe in probes):
        return
    reason = tools.gpu_blocker()
    if reason is not None:
        exit_with_error(
            f"the GPU is not free ({reason}); close the programs that "
            "use it and run again, or run another group"
        )


def run_notice(
    probes: Sequence[PerfProbe], minutes: float, repeats: int | None
) -> str:
    """
    Describe the length of the run and what it does to the machine.

    :param Sequence[PerfProbe] probes: The probes to run.
    :param float minutes: The estimate.
    :param int | None repeats: The repeat count, or None.
    :returns: The text shown before the question.
    :rtype: str
    """
    each = "" if repeats is None else f", {repeats} runs each"
    text = (
        f"This will time {len(probes)} {probe_word(len(probes))}{each}, "
        f"{length_text(minutes)}. "
    )
    text += stack_notice(probes)
    if any(probe.needs_gpu for probe in probes):
        return text + (
            "The GPU must be free: close games, video and other "
            "programs that use it, or the measurements are not valid."
        )
    return text + "It does not use the GPU."


def length_text(minutes: float) -> str:
    """
    Write an estimate in words that are right for 0 and 1.

    :param float minutes: The estimate.
    :returns: Such as `less than a minute` or `about 3 minutes`.
    :rtype: str
    """
    rounded = round(minutes)
    if rounded < 1:
        return "less than a minute"
    unit = "minute" if rounded == 1 else "minutes"
    return f"about {rounded} {unit}"


def probe_word(count: int) -> str:
    """
    Give the noun for a number of probes.

    :param int count: How many probes.
    :returns: `probe` for one, else `probes`.
    :rtype: str
    """
    return "probe" if count == 1 else "probes"


def stack_notice(probes: Sequence[PerfProbe]) -> str:
    """
    Say what the probes do to the stack, when they do anything.

    :param Sequence[PerfProbe] probes: The probes to run.
    :returns: Text ending in a space, empty when the probes touch
        nothing.
    :rtype: str
    """
    names = {probe.name for probe in probes}
    parts: list[str] = []
    if any(probe.needs_stack for probe in probes):
        parts.append("The Crisol stack must be up (llama-swap running).")
    if "cli.doctor_deep" in names:
        parts.append("`doctor --deep` loads a model (it uses the GPU).")
    if "cli.ui_start" in names:
        parts.append("`ui start` starts and stops Crisol's own Open WebUI.")
    if "cli.model_apply" in names:
        parts.append("`model apply` rewrites the config and restores it.")
    if any(probe.group == ProbeGroup.STACK for probe in probes):
        parts.append("The stack probes unload the loaded models first.")
    return "".join(f"{part} " for part in parts)


def run_probes(
    console: Console,
    tools: PerfRunTools,
    probes: Sequence[PerfProbe],
    repeats: int | None,
) -> int:
    """
    Run each probe, save its row and print its line.

    :param Console console: Where output goes.
    :param PerfRunTools tools: The perf tools.
    :param Sequence[PerfProbe] probes: The probes, in run order.
    :param int | None repeats: The repeat count, or None.
    :returns: How many probes were refused.
    :rtype: int
    :raises PerfToolError: If a tool fails.
    """
    refused = 0
    for probe in probes:
        summary = tools.run_probe(probe, repeats)
        tools.save(summary)
        say(console, summary_line(summary))
        refused += summary.status == ProbeStatus.REFUSED
    return refused


def summary_line(summary: PerfSummary) -> str:
    """
    Describe one finished probe on one line.

    :param PerfSummary summary: The result.
    :returns: Text such as "cli.help ok: median 2 s, range 1 to 3 s, n 3";
        a probe that did not measure shows its status and note.
    :rtype: str
    """
    if summary.status == ProbeStatus.REFUSED:
        return f"{summary.probe} {ProbeStatus.REFUSED}: {summary.note}"
    return (
        f"{summary.probe} {summary.status}: median {summary.median_s:g} s, "
        f"range {summary.min_s:g} to {summary.max_s:g} s, n {summary.n}"
    )
