"""Tests for the CLI probes (fake runner, scripted clock, no process).

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Sequence

import pytest

from crisol.application.perf.cli_probes import (
    CommandResult,
    probe_connect,
    probe_doctor,
    probe_doctor_deep,
    probe_help,
    probe_imports,
    probe_model_apply,
    probe_model_list,
    probe_ui_start,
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

    def __init__(
        self, result: CommandResult | None = None, container: str = ""
    ) -> None:
        """
        Store the result to return.

        :param CommandResult | None result: The result, success by default.
        :param str container: What `docker compose ps` prints: the id of
            an existing open-webui container, empty for none.
        :returns: Nothing.
        :rtype: None
        """
        self.result = result or CommandResult(returncode=0, stderr="")
        self.container = container
        self.calls: list[tuple[str, ...]] = []

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Record the command and return the fixed result.

        :param Sequence[str] args: The command line.
        :returns: The fixed result.
        :rtype: CommandResult
        """
        self.calls.append(tuple(args))
        if "ps" in args:
            return CommandResult(0, "", self.container)
        return self.result

    def crisol_calls(self) -> list[tuple[str, ...]]:
        """
        List the `crisol` commands run, without the docker checks.

        :returns: The calls that start with `crisol`.
        :rtype: list[tuple[str, ...]]
        """
        return [call for call in self.calls if call[0] == "crisol"]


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


IMPORT_STDERR = (
    "import time: self [us] | cumulative | imported package\n"
    "import time:       100 |        100 |   small\n"
    "import time:       900 |       1500 |   big\n"
)


def test_import_probe_parses_the_slowest_modules_from_stderr() -> None:
    """
    Check the import probe keeps the modules with the most own time.

    :returns: None. A pass means `big` comes before `small` and the command
        is `python -X importtime -c ...`.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=0, stderr=IMPORT_STDERR))
    result = probe_imports(runner, TickClock(), top=1)
    assert [m.module for m in result.modules] == ["big"]
    assert runner.calls[0][1:4] == ("-X", "importtime", "-c")


def test_import_probe_is_one_run_with_no_warmup() -> None:
    """
    Check the import probe runs the child once and times it.

    :returns: None. A pass means one command, n of 1 and warmup of 0.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=0, stderr=IMPORT_STDERR))
    result = probe_imports(runner, TickClock(), top=15)
    assert len(runner.calls) == 1
    assert (result.summary.n, result.summary.warmup) == (1, 0)
    assert result.summary.probe == "cli.imports"


def test_import_probe_failed_exit_is_a_failed_summary() -> None:
    """
    Check a crashing child is reported as failed with no modules.

    :returns: None. A pass means status failed and an empty module tuple.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=1, stderr=""))
    result = probe_imports(runner, TickClock(), top=15)
    assert result.summary.status == "failed"
    assert result.modules == ()


def test_a_failed_import_probe_notes_the_exit_code_and_no_warmup() -> None:
    """
    Check the failed import summary says why and counts no warmup.

    :returns: None. A pass means the note is the exit code and warmup 0.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=3, stderr=""))
    summary = probe_imports(runner, TickClock(), top=15).summary
    assert summary.note == "exit code 3"
    assert summary.warmup == 0


def test_the_import_probe_defaults_to_the_python_on_the_path() -> None:
    """
    Check the interpreter is `python` when none is given.

    :returns: None. A pass means the child command starts with `python`.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=0, stderr=IMPORT_STDERR))
    probe_imports(runner, TickClock(), top=1)
    assert runner.calls[0][0] == "python"


def test_stack_probes_run_the_expected_commands() -> None:
    """
    Check the command line of each probe against the running stack.

    :returns: None. A pass means every probe ran its own arguments, once
        for the warmup and once measured, one probe after the other.
    :rtype: None
    """
    runner = FakeRunner()
    probe_doctor(runner, TickClock(), 1, 1)
    probe_doctor_deep(runner, TickClock(), 1, 1)
    probe_connect(runner, TickClock(), 1, 1)
    probe_model_list(runner, TickClock(), 1, 1)
    assert [call[1:] for call in runner.calls[::2]] == [
        ("doctor",),
        ("doctor", "--deep"),
        ("connect", "continue"),
        ("model", "list"),
    ]


def test_stack_probe_names_are_in_the_cli_group() -> None:
    """
    Check the names the report and the baseline key on.

    :returns: None. A pass means dotted names in group cli.
    :rtype: None
    """
    runner = FakeRunner()
    summaries = [
        probe_doctor(runner, TickClock(), 1, 0),
        probe_doctor_deep(runner, TickClock(), 1, 0),
        probe_connect(runner, TickClock(), 1, 0),
        probe_model_list(runner, TickClock(), 1, 0),
    ]
    assert [s.probe for s in summaries] == [
        "cli.doctor",
        "cli.doctor_deep",
        "cli.connect_continue",
        "cli.model_list",
    ]
    assert {s.group for s in summaries} == {"cli"}


class RaisingRunner:
    """A runner whose every run fails to start a process."""

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Fail as if the executable were missing.

        :param Sequence[str] args: The command line, named in the error.
        :returns: Never.
        :rtype: CommandResult
        :raises OSError: Always.
        """
        raise OSError(f"no process for {args[0]}")


class FakeGuard:
    """
    A state guard that counts saves and restores.

    :ivar list[str] events: `save` and `restore`, in order.
    """

    def __init__(self) -> None:
        """
        Start with no events.

        :returns: Nothing.
        :rtype: None
        """
        self.events: list[str] = []

    def save(self) -> None:
        """
        Record a save.

        :returns: Nothing.
        :rtype: None
        """
        self.events.append("save")

    def restore(self) -> None:
        """
        Record a restore.

        :returns: Nothing.
        :rtype: None
        """
        self.events.append("restore")


def test_model_apply_saves_once_and_restores_after_the_runs() -> None:
    """
    Check the files are saved before and restored after the probe.

    :returns: None. A pass means one save, then one restore, with every
        run of `model apply` between, and no `--yes` (it never unloads).
    :rtype: None
    """
    guard = FakeGuard()
    runner = FakeRunner()
    summary = probe_model_apply(runner, TickClock(), guard, RUNS, WARMUP)
    assert guard.events == ["save", "restore"]
    assert runner.calls == [("crisol", "model", "apply")] * (RUNS + WARMUP)
    assert summary.probe == "cli.model_apply"


def test_model_apply_restores_even_when_the_runner_raises() -> None:
    """
    Check the restore happens when a run blows up.

    :returns: None. A pass means the error propagates and the guard
        restored the state.
    :rtype: None
    """

    guard = FakeGuard()
    with pytest.raises(OSError, match="no process"):
        probe_model_apply(RaisingRunner(), TickClock(), guard, RUNS, WARMUP)
    assert guard.events == ["save", "restore"]


def test_ui_start_stops_after_every_run_and_times_only_the_start() -> None:
    """
    Check each start is followed by a stop that is not timed.

    :returns: None. A pass means start, stop alternate and the median is
        one tick, the stop adding no reading.
    :rtype: None
    """
    runner = FakeRunner()
    summary = probe_ui_start(
        runner, TickClock(), lambda: False, runs=2, warmup=1
    )
    names = [call[1:] for call in runner.crisol_calls()]
    assert names == [("ui", "start"), ("ui", "stop")] * 3
    assert summary.median_s == 1.0
    assert summary.probe == "cli.ui_start"


def test_ui_start_refuses_when_the_port_is_taken() -> None:
    """
    Check that a busy Open WebUI port means nothing is started.

    :returns: None. A pass means status refused, no command ran and the
        note does not name a port that may not be the one checked.
    :rtype: None
    """
    runner = FakeRunner()
    summary = probe_ui_start(
        runner, TickClock(), lambda: True, runs=2, warmup=1
    )
    assert summary.status == "refused"
    assert runner.crisol_calls() == []
    assert "Open WebUI port" in summary.note
    assert "3000" not in summary.note


def test_ui_start_stops_even_when_the_start_fails() -> None:
    """
    Check a failed start is still followed by a stop and is flagged.

    :returns: None. A pass means partial status and a stop after the start.
    :rtype: None
    """
    runner = FakeRunner(CommandResult(returncode=1))
    summary = probe_ui_start(
        runner, TickClock(), lambda: False, runs=1, warmup=0
    )
    assert summary.status == "partial"
    crisol = runner.crisol_calls()
    assert [c[1:] for c in crisol] == [("ui", "start"), ("ui", "stop")]


def test_ui_start_refuses_when_a_stopped_container_exists() -> None:
    """
    Check that a container of the project that the probe did not start is
    never removed by the stop.

    :returns: None. A pass means status refused, no `crisol` command ran
        and the note names the container.
    :rtype: None
    """
    runner = FakeRunner(container="abc123")
    summary = probe_ui_start(
        runner, TickClock(), lambda: False, runs=2, warmup=1
    )
    assert summary.status == "refused"
    assert runner.crisol_calls() == []
    assert "container" in summary.note


def test_ui_start_refuses_when_the_stack_is_down() -> None:
    """
    Check that the probe does not leave llama-swap in another state than
    it found it: with the stack down it starts nothing.

    :returns: None. A pass means status refused and no `crisol` command.
    :rtype: None
    """
    runner = FakeRunner()
    summary = probe_ui_start(
        runner,
        TickClock(),
        lambda: False,
        runs=1,
        warmup=0,
        stack_up=lambda: False,
    )
    assert summary.status == "refused"
    assert runner.crisol_calls() == []
    assert "llama-swap" in summary.note


def test_ui_start_checks_the_port_before_every_run() -> None:
    """
    Check that the port is read again before each run, so a program that
    takes it in the middle of the probe stops the probe.

    :returns: None. A pass means the first run happened, the port was
        taken before the second, and the summary is partial with a note
        and one measured run.
    :rtype: None
    """
    answers = iter([False, True])
    runner = FakeRunner()
    summary = probe_ui_start(
        runner, TickClock(), lambda: next(answers), runs=3, warmup=0
    )
    assert [c[1:] for c in runner.crisol_calls()] == [
        ("ui", "start"),
        ("ui", "stop"),
    ]
    assert summary.status == "partial"
    assert summary.n == 1
    assert "port" in summary.note
