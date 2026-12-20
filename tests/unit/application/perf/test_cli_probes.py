"""Tests for the CLI probes (fake runner, scripted clock, no process).

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Sequence

from crisol.application.perf.cli_probes import (
    CommandResult,
    probe_help,
    probe_version,
)

RUNS = 3
WARMUP = 1


class FakeRunner:
    """
    A runner that records the commands and returns a fixed result.

    :ivar CommandResult result: What every run returns.
    :ivar list[tuple[str, ...]] calls: The commands run, in order.
    """

    def __init__(self, result: CommandResult | None = None) -> None:
        """
        Store the result to return.

        :param CommandResult | None result: The result, success by default.
        :returns: Nothing.
        :rtype: None
        """
        self.result = result or CommandResult(returncode=0, stderr="")
        self.calls: list[tuple[str, ...]] = []

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Record the command and return the fixed result.

        :param Sequence[str] args: The command line.
        :returns: The fixed result.
        :rtype: CommandResult
        """
        self.calls.append(tuple(args))
        return self.result


class TickClock:
    """
    A clock that moves one second at every reading.

    :ivar float now: The current reading.
    """

    def __init__(self) -> None:
        """
        Start at zero.

        :returns: Nothing.
        :rtype: None
        """
        self.now = 0.0

    def __call__(self) -> float:
        """
        Advance and return the time.

        :returns: The new reading.
        :rtype: float
        """
        self.now += 1.0
        return self.now


def test_help_probe_runs_crisol_help_with_one_warmup() -> None:
    """
    Check the command line, the run count and the warmup of the help probe.

    :returns: None. A pass means warmup plus runs commands of
        `crisol --help` ran and the summary says n, warmup and name.
    :rtype: None
    """
    runner = FakeRunner()
    summary = probe_help(runner, TickClock(), RUNS, WARMUP)
    assert runner.calls == [("crisol", "--help")] * (RUNS + WARMUP)
    assert (summary.probe, summary.group) == ("cli.help", "cli")
    assert (summary.n, summary.warmup) == (RUNS, WARMUP)


def test_version_probe_runs_the_version_subcommand() -> None:
    """
    Check the version probe uses the `version` subcommand.

    :returns: None. A pass means the command is `crisol version` and the
        median is the one-second tick of the scripted clock.
    :rtype: None
    """
    runner = FakeRunner()
    summary = probe_version(runner, TickClock(), RUNS, WARMUP)
    assert runner.calls[0] == ("crisol", "version")
    assert summary.probe == "cli.version"
    assert summary.median_s == 1.0


def test_nonzero_exit_makes_the_summary_partial_with_a_note() -> None:
    """
    Check that a failing command is reported, not hidden.

    :returns: None. A pass means status is partial and the note names the
        exit code.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=2, stderr=""))
    summary = probe_help(runner, TickClock(), RUNS, WARMUP)
    assert summary.status == "partial"
    assert "2" in summary.note
