"""Probes of the `crisol` command line, run as child processes.

The runner and the clock are injected, so a test scripts both and starts no
process. Only the wall time of the child is timed.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from crisol.application.perf.stats import (
    ModuleImport,
    parse_importtime,
    summarize,
)
from crisol.application.perf.timer import time_once, time_runs
from crisol.domain.perf import PerfProbe, PerfSample, PerfSummary

CRISOL = ("crisol",)
CLI_GROUP = "cli"
IMPORT_TARGET = "import crisol.entrypoints.cli.main"
UI_SERVICE = "open-webui"
COMPOSE_FILE = "deploy/runtime/compose.yaml"
CONTAINER_LISTING = (
    "docker",
    "compose",
    "-f",
    COMPOSE_FILE,
    "ps",
    "-a",
    "-q",
    UI_SERVICE,
)
PORT_NOTE = "the Open WebUI port is in use, nothing started"
CONTAINER_NOTE = (
    "an open-webui container of this project exists (the probe's stop "
    "would remove it), nothing started"
)
STACK_DOWN_NOTE = (
    "llama-swap is not running, so the probe would leave it running; "
    "start the stack yourself first, nothing started"
)


@dataclass(frozen=True, slots=True)
class CommandResult:
    """
    What a finished child process left behind.

    :ivar int returncode: The exit code.
    :ivar str stderr: Captured standard error, empty when not captured.
    :ivar str stdout: Captured standard output, empty when not captured.
    """

    returncode: int
    stderr: str = ""
    stdout: str = ""


@dataclass(frozen=True, slots=True)
class ImportProbeResult:
    """
    The outcome of the import-time probe.

    :ivar PerfSummary summary: The wall time of the one run.
    :ivar tuple[ModuleImport, ...] modules: The slowest modules by own
        time, empty when the run failed.
    """

    summary: PerfSummary
    modules: tuple[ModuleImport, ...]


class CommandRunner(Protocol):
    """
    Runs a command line to its end and returns the result.

    Invariants: blocks until the process exits; never raises for a non-zero
    exit code.

    Since: v0.8.0.
    """

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Run the command.

        :param Sequence[str] args: The full command line.
        :returns: The exit code and the captured standard error.
        :rtype: CommandResult
        """
        ...


class StateGuard(Protocol):
    """
    Saves files a probe may change and puts them back.

    Invariants: `restore` after `save` leaves the files as they were.

    Since: v0.8.0.
    """

    def save(self) -> None:
        """
        Keep a copy of the files.

        :returns: Nothing.
        :rtype: None
        """
        ...

    def restore(self) -> None:
        """
        Put the saved files back.

        :returns: Nothing.
        :rtype: None
        """
        ...


def probe_help(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol --help`.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.help`.
    :rtype: PerfSummary
    """
    return time_command("cli.help", ("--help",), runner, clock, runs, warmup)


def probe_version(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol version` (the version is a subcommand, not a flag).

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.version`.
    :rtype: PerfSummary
    """
    return time_command(
        "cli.version", ("version",), runner, clock, runs, warmup
    )


def probe_imports(
    runner: CommandRunner,
    clock: Callable[[], float],
    top: int,
    python: str = "python",
) -> ImportProbeResult:
    """
    Run `python -X importtime` once and keep the slowest modules.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int top: How many modules to keep, 1 or greater.
    :param str python: The interpreter of the project environment.
    :returns: The one-run summary `cli.imports` and the top modules.
    :rtype: ImportProbeResult
    """
    command = (python, "-X", "importtime", "-c", IMPORT_TARGET)
    results: list[CommandResult] = []
    sample = time_once(lambda: results.append(runner.run(command)), clock)
    probe = PerfProbe("cli.imports", CLI_GROUP, needs_gpu=False)
    if results[0].returncode != 0:
        note = f"exit code {results[0].returncode}"
        summary = summarize(probe, [sample], 0, status="failed", note=note)
        return ImportProbeResult(summary, ())
    modules = parse_importtime(results[0].stderr, top)
    return ImportProbeResult(summarize(probe, [sample], 0), modules)


def probe_doctor(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol doctor` against the running stack.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.doctor`.
    :rtype: PerfSummary
    """
    return time_command("cli.doctor", ("doctor",), runner, clock, runs, warmup)


def probe_doctor_deep(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol doctor --deep` against the running stack.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.doctor_deep`.
    :rtype: PerfSummary
    """
    return time_command(
        "cli.doctor_deep", ("doctor", "--deep"), runner, clock, runs, warmup
    )


def probe_connect(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol connect continue` against the running stack.

    Without `--write` the command only prints, so nothing is changed.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.connect_continue`.
    :rtype: PerfSummary
    """
    return time_command(
        "cli.connect_continue",
        ("connect", "continue"),
        runner,
        clock,
        runs,
        warmup,
    )


def probe_model_list(
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol model list` against the running stack.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.model_list`.
    :rtype: PerfSummary
    """
    return time_command(
        "cli.model_list", ("model", "list"), runner, clock, runs, warmup
    )


def probe_model_apply(
    runner: CommandRunner,
    clock: Callable[[], float],
    guard: StateGuard,
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol model apply`, restoring the config files afterwards.

    It never passes `--yes`, so it cannot unload a running model: with one
    loaded the command exits non-zero and the summary is partial.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param StateGuard guard: Saves and restores the generated config.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary of the probe `cli.model_apply`.
    :rtype: PerfSummary
    """
    guard.save()
    try:
        return time_command(
            "cli.model_apply", ("model", "apply"), runner, clock, runs, warmup
        )
    finally:
        guard.restore()


def probe_ui_start(
    runner: CommandRunner,
    clock: Callable[[], float],
    port_taken: Callable[[], bool],
    runs: int,
    warmup: int,
    stack_up: Callable[[], bool] | None = None,
) -> PerfSummary:
    """
    Time `crisol ui start` to ready; stop it after every run, untimed.

    Before every run (not only the first) it checks that nothing of the
    user's is in the way, and stops there when something is: the Open
    WebUI port in use, a container of the project that the probe did not
    start (the stop removes it) or, when `stack_up` is given, llama-swap
    not running (the start would leave it running). With nothing measured
    yet it is refused; after some runs it is partial, with the reason in
    the note.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param Callable[[], bool] port_taken: True when the Open WebUI port
        of the Compose file is in use.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :param Callable[[], bool] | None stack_up: True when llama-swap
        answers; None skips the check.
    :returns: The summary of the probe `cli.ui_start`.
    :rtype: PerfSummary
    """
    probe = PerfProbe("cli.ui_start", CLI_GROUP, False, needs_stack=True)
    start = (*CRISOL, "ui", "start")
    stop = (*CRISOL, "ui", "stop")
    codes: list[int] = []
    samples: list[PerfSample] = []
    for index in range(warmup + runs):
        reason = ui_blocker(runner, port_taken, stack_up)
        if reason is not None:
            return stopped_summary(probe, samples, warmup, reason)
        sample = time_start_then_stop(runner, clock, start, stop, codes)
        if index >= warmup:
            samples.append(sample)
    return summarize_command(probe.name, samples, warmup, codes)


def ui_blocker(
    runner: CommandRunner,
    port_taken: Callable[[], bool],
    stack_up: Callable[[], bool] | None,
) -> str | None:
    """
    Say why `ui start` and `ui stop` must not run now, or None.

    :param CommandRunner runner: Lists the containers of the project.
    :param Callable[[], bool] port_taken: True when the port is in use.
    :param Callable[[], bool] | None stack_up: True when llama-swap
        answers, or None to skip the check.
    :returns: The note, or None when the probe may go on.
    :rtype: str | None
    """
    if stack_up is not None and not stack_up():
        return STACK_DOWN_NOTE
    if port_taken():
        return PORT_NOTE
    if runner.run(CONTAINER_LISTING).stdout.strip():
        return CONTAINER_NOTE
    return None


def stopped_summary(
    probe: PerfProbe,
    samples: Sequence[PerfSample],
    warmup: int,
    reason: str,
) -> PerfSummary:
    """
    Summarize a probe that stopped before its last run.

    :param PerfProbe probe: The probe.
    :param Sequence[PerfSample] samples: The runs measured so far.
    :param int warmup: Runs discarded first.
    :param str reason: Why it stopped.
    :returns: A refused summary with no run, else a partial one.
    :rtype: PerfSummary
    """
    if not samples:
        return refused_summary(probe, reason)
    return summarize(probe, samples, warmup, status="partial", note=reason)


def time_start_then_stop(
    runner: CommandRunner,
    clock: Callable[[], float],
    start: Sequence[str],
    stop: Sequence[str],
    codes: list[int],
) -> PerfSample:
    """
    Time the start, then stop what it started, outside the timed region.

    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param Sequence[str] start: The start command line.
    :param Sequence[str] stop: The stop command line.
    :param list[int] codes: Receives the exit code of the start.
    :returns: The sample of the start.
    :rtype: PerfSample
    """
    try:
        return time_once(
            lambda: codes.append(runner.run(start).returncode), clock
        )
    finally:
        runner.run(stop)


def refused_summary(probe: PerfProbe, note: str) -> PerfSummary:
    """
    Build the summary of a probe that was not run.

    :param PerfProbe probe: The probe.
    :param str note: Why nothing ran.
    :returns: A summary with status refused and zero times.
    :rtype: PerfSummary
    """
    return PerfSummary(
        probe=probe.name,
        group=probe.group,
        n=1,
        warmup=0,
        min_s=0.0,
        median_s=0.0,
        max_s=0.0,
        status="refused",
        note=note,
    )


def time_command(
    name: str,
    arguments: Sequence[str],
    runner: CommandRunner,
    clock: Callable[[], float],
    runs: int,
    warmup: int,
) -> PerfSummary:
    """
    Time `crisol <arguments>` and summarize the runs.

    :param str name: The probe name.
    :param Sequence[str] arguments: The arguments after `crisol`.
    :param CommandRunner runner: Runs the child process.
    :param Callable[[], float] clock: Returns the time in seconds.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary; partial when a run exited non-zero.
    :rtype: PerfSummary
    """
    command = (*CRISOL, *arguments)
    codes: list[int] = []

    def action() -> None:
        codes.append(runner.run(command).returncode)

    samples = time_runs(action, clock, runs, warmup)
    return summarize_command(name, samples, warmup, codes)


def summarize_command(
    name: str,
    samples: Sequence[PerfSample],
    warmup: int,
    codes: Sequence[int],
) -> PerfSummary:
    """
    Summarize the samples and flag any non-zero exit code.

    :param str name: The probe name.
    :param Sequence[PerfSample] samples: The measured runs.
    :param int warmup: Runs discarded first.
    :param Sequence[int] codes: Exit codes of every run, warmup included.
    :returns: A summary with status ok or partial.
    :rtype: PerfSummary
    """
    probe = PerfProbe(name=name, group=CLI_GROUP, needs_gpu=False)
    bad = sorted({code for code in codes if code != 0})
    if not bad:
        return summarize(probe, samples, warmup)
    note = f"non-zero exit code {bad}"
    return summarize(probe, samples, warmup, status="partial", note=note)
