"""Tests for profiling the commands, on fakes.

No test starts a process or the real command line; the entry point, the
runners and the clock are fakes and every file lives under `tmp_path`.
The file is ordered constants, functions, then tests.
"""

import os
from collections.abc import Sequence
from pathlib import Path

import pytest

from crisol.application.perf.cli_probes import CommandResult
from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.perf_profiles import (
    MAX_STORED_FUNCTIONS,
    profile_functions,
    profile_overhead,
    read_profile_rows_of,
    save_profile,
)
from crisol.domain.perf import FunctionProfile
from tests.unit.application.perf.perf_support import (
    NOW,
    Rig,
    ScriptedCommands,
    TickClock,
    make_rig,
)

PLAN = "config/tune/ctx-kv-batch.yaml"


def make_fixtures(folder: Path) -> Path:
    """
    Create the recorded inputs the profiled commands read.

    :param Path folder: The test folder; the fixtures go in `fixtures`.
    :returns: The fixtures folder.
    :rtype: Path
    """
    fixtures = folder / "fixtures"
    (fixtures / "tune").mkdir(parents=True)
    (fixtures / "tune_experiment.yaml").write_text("name: x\n")
    (fixtures / "bench.csv").write_text("at\n")
    (fixtures / "eval.csv").write_text("at\n")
    return fixtures


class NoDumpRunner:
    """
    A command runner that succeeds and writes nothing.
    """

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Pretend the command ran.

        :param Sequence[str] args: Ignored.
        :returns: A result with exit code 0.
        :rtype: CommandResult
        """
        del args
        return CommandResult(0)


class SlowPlainCommands(ScriptedCommands):
    """
    A command runner whose plain commands take five more seconds than the
    profiled ones, on the given clock.

    :ivar TickClock clock: The clock to move.
    """

    def __init__(self, clock: TickClock) -> None:
        """
        Build the runner.

        :param TickClock clock: The clock the timed runs read.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__()
        self.clock = clock

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Run the command, making a plain one slow.

        :param Sequence[str] args: The command line.
        :returns: The scripted result.
        :rtype: CommandResult
        """
        if "cProfile" not in args:
            self.clock.now += 5.0
        return super().run(args)


class CostedCommands(ScriptedCommands):
    """
    A command runner that moves the clock by a set time per kind of
    command.

    :ivar TickClock clock: The clock to move.
    :ivar float plain_s: Seconds added by a plain command.
    :ivar float profiled_s: Seconds added by a profiled command.
    """

    def __init__(
        self, clock: TickClock, plain_s: float, profiled_s: float
    ) -> None:
        """
        Build the runner.

        :param TickClock clock: The clock the timed runs read.
        :param float plain_s: Seconds added by a plain command.
        :param float profiled_s: Seconds added by a profiled command.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__()
        self.clock = clock
        self.plain_s = plain_s
        self.profiled_s = profiled_s

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Run the command, moving the clock by its kind's time.

        :param Sequence[str] args: The command line.
        :returns: The scripted result.
        :rtype: CommandResult
        """
        profiled = "cProfile" in args
        self.clock.now += self.profiled_s if profiled else self.plain_s
        return super().run(args)


def profile(rig: Rig, name: str, arguments: tuple[str, ...]) -> None:
    """
    Profile an in-process command.

    :param Rig rig: The fakes.
    :param str name: The command name.
    :param tuple[str, ...] arguments: Its arguments after `crisol`.
    :returns: Nothing.
    :rtype: None
    """
    profile_functions(rig.parts, name, arguments, True)


def test_a_command_runs_in_process_and_returns_functions(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the entry point got the arguments and the
        result lists functions with at least one call each.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    assert rig.entries == [(("--help",), {})]
    assert functions
    assert all(isinstance(f, FunctionProfile) for f in functions)


def test_tune_plan_uses_the_shipped_example(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means `tune plan` gets the example experiment
        file as its argument.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    profile(rig, "tune plan", ("tune", "plan"))
    assert rig.entries[0][0] == ("tune", "plan", PLAN)


def test_tune_report_reads_the_recorded_runs_not_the_users(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means `tune report` gets the recorded
        experiment file and the results folder is set to the fixture, so
        the user's own results are never read.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    fixtures = make_fixtures(tmp_path)
    profile(rig, "tune report", ("tune", "report"))
    argv, env = rig.entries[0]
    assert argv == ("tune", "report", str(fixtures / "tune_experiment.yaml"))
    assert env == {"CRISOL_TUNE_DIR": str(fixtures / "tune")}


def test_bench_reports_read_recorded_csv_files(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means each report command is pointed at its
        recorded CSV by an environment value, and no argument is added.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    fixtures = make_fixtures(tmp_path)
    profile(rig, "bench report", ("bench", "report"))
    profile(rig, "bench eval report", ("bench", "eval", "report"))
    assert rig.entries[0] == (
        ("bench", "report"),
        {"CRISOL_BENCH_CSV": str(fixtures / "bench.csv")},
    )
    assert rig.entries[1] == (
        ("bench", "eval", "report"),
        {"CRISOL_EVAL_CSV": str(fixtures / "eval.csv")},
    )


def test_a_missing_fixture_is_a_clear_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means no fixture folder gives an error that
        names the file and says to run from the repository.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    with pytest.raises(PerfError, match="repository"):
        profile(rig, "bench report", ("bench", "report"))
    assert rig.entries == []


def test_the_test_suite_is_profiled_around_pytest(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the suite ran as `python -m cProfile -o
        <file> -m pytest -m "not slow" -q` and its dump was read.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "tests", (), False)
    (call,) = rig.commands.calls
    assert call[:3] == ("python-for-tests", "-m", "cProfile")
    assert call[3] == "-o"
    assert call[5:] == ("-m", "pytest", "-m", "not slow", "-q")
    assert functions
    assert rig.entries == []


def test_a_suite_that_wrote_no_dump_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a missing dump file is an error that
        says no profile was written, not a crash.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    rig.commands.calls.clear()
    object.__setattr__(rig.parts, "commands", NoDumpRunner())
    with pytest.raises(PerfError, match="no profile"):
        profile_functions(rig.parts, "tests", (), False)


def test_the_overhead_is_the_profiled_median_over_the_plain_one(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means both forms ran as children, with the
        fixture's environment values, and with the one-second tick clock
        the two medians are equal so the factor is 1.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    make_fixtures(tmp_path)
    factor = profile_overhead(
        rig.parts, "bench report", ("bench", "report"), True
    )
    assert factor == 1.0
    plain = [c for c in rig.commands.calls if "cProfile" not in c]
    profiled = [c for c in rig.commands.calls if "cProfile" in c]
    assert plain
    assert profiled
    assert plain[0][0] == "env"
    assert plain[0][2:] == ("crisol", "bench", "report")
    assert profiled[0][2:5] == ("python-for-tests", "-m", "cProfile")
    assert profiled[0][-3:] == ("/venv/bin/crisol", "bench", "report")[-3:]


def test_the_suite_overhead_is_unknown(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the suite is not run twice just to
        measure the profiler, and nothing ran.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    assert profile_overhead(rig.parts, "tests", (), False) is None
    assert rig.commands.calls == []


def test_saved_functions_read_back_with_the_facts(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means every function is a row with the
        command, the commit, the version, the machine and the factor.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    save_profile(rig.parts, "help", functions, 1.5)
    rows = read_profile_rows_of(rig.parts, None)
    assert len(rows) == len(functions)
    first = rows[0]
    assert (first.command, first.git_sha) == ("help", "abc1234")
    assert (first.crisol_version, first.machine) == ("0.0.1", "test machine")
    assert first.overhead_factor == 1.5


def test_only_the_busiest_functions_are_stored(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a command with more functions than the
        cap keeps the top by own time plus the top by calls, each
        function once.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    count = MAX_STORED_FUNCTIONS * 3
    functions = [
        FunctionProfile("m", f"f{i}", i, 1 + (count - i), i / 1000, i / 1000)
        for i in range(count)
    ]
    save_profile(rig.parts, "help", functions, None)
    stored = {
        row.function.function for row in read_profile_rows_of(rig.parts, None)
    }
    slowest = {f"f{i}" for i in range(count - MAX_STORED_FUNCTIONS, count)}
    busiest = {f"f{i}" for i in range(MAX_STORED_FUNCTIONS)}
    assert stored == slowest | busiest
    assert len(stored) == 2 * MAX_STORED_FUNCTIONS


def test_a_small_profile_is_stored_whole(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a command under the cap loses nothing.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    save_profile(rig.parts, "help", functions, None)
    assert len(read_profile_rows_of(rig.parts, None)) == len(functions)


def test_reading_profiles_by_sha(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a sha that was not saved gives nothing
        and the saved one gives its rows.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    save_profile(rig.parts, "help", functions, None)
    assert read_profile_rows_of(rig.parts, "zzz") == ()
    assert read_profile_rows_of(rig.parts, "abc1234")


def test_noise_that_makes_the_profiled_run_faster_gives_a_factor_of_one(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a profiled child that happened to run
        faster than the plain one (the profiler cannot speed a command
        up, so it is noise) is a factor of 1, never below.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    clock = rig.parts.stack.clock
    assert isinstance(clock, TickClock)
    object.__setattr__(rig.parts, "commands", SlowPlainCommands(clock))
    assert profile_overhead(rig.parts, "help", ("--help",), True) == 1.0


def test_the_suite_dump_is_named_suite_prof(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the dump of the suite is a file called
        `suite.prof`.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    profile_functions(rig.parts, "tests", (), False)
    (call,) = rig.commands.calls
    assert Path(call[4]).name == "suite.prof"


def test_a_missing_suite_dump_error_gives_the_command_line(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error text has the whole command
        line, words separated by one space.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    object.__setattr__(rig.parts, "commands", NoDumpRunner())
    with pytest.raises(PerfError) as caught:
        profile_functions(rig.parts, "tests", (), False)
    text = str(caught.value)
    assert text.startswith("no profile was written by the command: ")
    assert " -m cProfile -o " in text
    assert text.endswith(" -m pytest -m not slow -q")


def test_a_missing_fixture_error_names_the_file(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the error has the path that is missing.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    with pytest.raises(PerfError, match=r"bench\.csv"):
        profile(rig, "bench report", ("bench", "report"))


def test_the_profiled_child_writes_its_dump_to_devnull(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the profiled child has the `-o` flag
        followed by the null device.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    profile_overhead(rig.parts, "help", ("--help",), True)
    (profiled, *_) = [c for c in rig.commands.calls if "cProfile" in c]
    assert profiled[profiled.index("-o") + 1] == os.devnull


def test_the_overhead_is_rounded_to_two_decimals(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means medians of 3 s and 3.1415 s give 1.05.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    clock = rig.parts.stack.clock
    assert isinstance(clock, TickClock)
    commands = CostedCommands(clock, 2.0, 2.1415)
    object.__setattr__(rig.parts, "commands", commands)
    assert profile_overhead(rig.parts, "help", ("--help",), True) == 1.05


def test_a_plain_command_that_took_no_time_gives_no_factor(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a clock that never moves gives None and
        no division by zero.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    object.__setattr__(rig.parts.stack, "clock", lambda: 0.0)
    assert profile_overhead(rig.parts, "help", ("--help",), True) is None


def test_the_saved_rows_carry_the_time_of_the_profile(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means every stored row has the time the facts
        gave.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    save_profile(rig.parts, "help", functions, None)
    rows = read_profile_rows_of(rig.parts, None)
    assert {row.timestamp for row in rows} == {NOW}


def test_saving_upgrades_an_older_profile_header_with_the_given_writer(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a file with a leading part of the header
        is rewritten by the parts' writer and then takes the rows.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    path = rig.parts.files.profile_csv
    path.parent.mkdir(parents=True)
    path.write_text("timestamp,git_sha\r\n")
    functions = profile_functions(rig.parts, "help", ("--help",), True)
    save_profile(rig.parts, "help", functions, None)
    assert len(read_profile_rows_of(rig.parts, None)) == len(functions)
