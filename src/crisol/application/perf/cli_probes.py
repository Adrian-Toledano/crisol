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


@dataclass(frozen=True, slots=True)
class CommandResult:
    """
    What a finished child process left behind.

    :ivar int returncode: The exit code.
    :ivar str stderr: Captured standard error, empty when not captured.
    """

    returncode: int
    stderr: str = ""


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
