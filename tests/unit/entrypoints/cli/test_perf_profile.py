"""Tests for `crisol perf profile` and `perf report --profile`.

The tools are hand-made fakes that return canned functions; nothing is
profiled and no file is read.

The file is ordered constants, classes, functions, then tests.
"""

from datetime import UTC, datetime
from io import StringIO

import pytest
import typer
from rich.console import Console

from crisol.application.perf.profile_csv import ProfileCsvRow
from crisol.domain.perf import FunctionProfile
from crisol.entrypoints.cli import perf_profile
from crisol.entrypoints.cli.perf_profile import (
    PROFILED_COMMANDS,
    PerfProfileReportTools,
    PerfProfileTools,
    ProfiledCommand,
)
from crisol.entrypoints.cli.perf_run import PerfToolError

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
FUNCTIONS = (
    FunctionProfile("m/a.py", "slow", 3, 2, 3.0, 3.5),
    FunctionProfile("m/b.py", "busy", 9, 90, 1.0, 1.0),
)


class Calls:
    """
    What the fake tools were asked.

    :ivar list[str] ran: The names of the commands profiled.
    :ivar list[tuple[str, int, float | None]] saved: Name, how many
        functions and the overhead of each save.
    :ivar list[str | None] reads: The shas read.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.ran: list[str] = []
        self.saved: list[tuple[str, int, float | None]] = []
        self.reads: list[str | None] = []


def make_tools(
    calls: Calls, overhead: float | None = 1.45, fail: bool = False
) -> PerfProfileTools:
    """
    Build tools that return canned functions.

    :param Calls calls: Collects what was asked.
    :param float | None overhead: The factor the tools report.
    :param bool fail: Make the profiler tool fail.
    :returns: The tools.
    :rtype: PerfProfileTools
    """

    def run(command: ProfiledCommand) -> tuple[FunctionProfile, ...]:
        if fail:
            raise PerfToolError("could not profile")
        calls.ran.append(command.name)
        return FUNCTIONS

    def measure(_command: ProfiledCommand) -> float | None:
        return overhead

    def save(
        name: str,
        functions: tuple[FunctionProfile, ...],
        factor: float | None,
    ) -> None:
        calls.saved.append((name, len(functions), factor))

    return PerfProfileTools(run, measure, save)


def make_rows(
    command: str = "tune plan", sha: str = "abc"
) -> tuple[ProfileCsvRow, ...]:
    """
    Build the stored rows of one profiled command.

    :param str command: The command name.
    :param str sha: The commit.
    :returns: One row per canned function.
    :rtype: tuple[ProfileCsvRow, ...]
    """
    return tuple(
        ProfileCsvRow(f, command, NOW, sha, overhead_factor=1.5)
        for f in FUNCTIONS
    )


def profile_it(
    tools: PerfProfileTools, names: tuple[str, ...] = ()
) -> list[str]:
    """
    Run `perf profile` and return the printed lines.

    :param PerfProfileTools tools: The tools.
    :param tuple[str, ...] names: The commands asked for.
    :returns: The console lines.
    :rtype: list[str]
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_profile.profile_command(console, tools, names)
    return buffer.getvalue().splitlines()


def report_it(
    rows: tuple[ProfileCsvRow, ...],
    names: tuple[str, ...] = (),
    sha: str | None = None,
    calls: Calls | None = None,
) -> list[str]:
    """
    Run `perf report --profile` and return the printed lines.

    :param tuple[ProfileCsvRow, ...] rows: What the tools read.
    :param tuple[str, ...] names: The commands asked for.
    :param str | None sha: The `--sha` option.
    :param Calls | None calls: Collects the shas read.
    :returns: The console lines.
    :rtype: list[str]
    """
    seen = calls or Calls()

    def read(wanted: str | None) -> tuple[ProfileCsvRow, ...]:
        seen.reads.append(wanted)
        return rows

    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_profile.report_profile_command(
        console, PerfProfileReportTools(read), names, sha=sha
    )
    return buffer.getvalue().splitlines()


def test_the_plan_commands_are_listed() -> None:
    """
    The profiled commands are the plan's list, without a GPU.

    :returns: None. A pass means the names, the suite last and no GPU one.
    :rtype: None
    """
    names = [command.name for command in PROFILED_COMMANDS]
    assert names == [
        "help",
        "doctor",
        "connect continue",
        "tune plan",
        "tune report",
        "bench report",
        "bench eval report",
        "tests",
    ]
    assert PROFILED_COMMANDS[-2].in_process is not False
    assert PROFILED_COMMANDS[-1].in_process is False


def test_no_names_profiles_every_command_in_order() -> None:
    """
    Without names the whole list is profiled.

    :returns: None. A pass means every command ran once, in list order.
    :rtype: None
    """
    calls = Calls()
    profile_it(make_tools(calls))
    assert calls.ran == [c.name for c in PROFILED_COMMANDS]


def test_named_commands_run_only_those() -> None:
    """
    Naming commands limits the run.

    :returns: None. A pass means only `doctor` ran.
    :rtype: None
    """
    calls = Calls()
    profile_it(make_tools(calls), ("doctor",))
    assert calls.ran == ["doctor"]


def test_unknown_command_is_refused_before_anything_runs() -> None:
    """
    A name outside the list is an error that names the choices.

    :returns: None. A pass means exit code 1 and nothing ran.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as stop:
        profile_it(make_tools(calls), ("doctor", "nope"))
    assert stop.value.exit_code == 1
    assert calls.ran == []


def test_every_command_is_saved_with_its_overhead() -> None:
    """
    Each profile is saved with all its functions and the overhead factor.

    :returns: None. A pass means one save per command, 2 functions, 1.45.
    :rtype: None
    """
    calls = Calls()
    profile_it(make_tools(calls), ("doctor", "help"))
    assert calls.saved == [("help", 2, 1.45), ("doctor", 2, 1.45)]


def test_output_has_both_tables_and_the_honesty_note() -> None:
    """
    The output says the numbers are ranks, and has the two tables.

    :returns: None. A pass means the heading (the second line) has the
        factor and the note, and both table titles and the slow function
        are listed.
    :rtype: None
    """
    lines = profile_it(make_tools(Calls()), ("doctor",))
    text = "\n".join(lines)
    assert "doctor" in lines[1]
    assert "1.45x" in lines[1]
    assert "not seconds" in lines[1]
    assert "by own time" in text
    assert "by call count" in text
    assert "m/a.py:slow:3" in text


def test_own_time_table_lists_the_slowest_first() -> None:
    """
    In the own-time table the function with the most own time is first.

    :returns: None. A pass means `slow` appears before `busy` there, and
        `busy` before `slow` in the call table.
    :rtype: None
    """
    text = "\n".join(profile_it(make_tools(Calls()), ("doctor",)))
    own, calls = text.split("by call count")
    assert own.index("slow") < own.index("busy")
    assert calls.index("busy") < calls.index("slow")


def test_shares_are_printed_as_percentages() -> None:
    """
    The share of the total own time is printed as a percentage.

    :returns: None. A pass means 75.0% for 3 of 4 seconds.
    :rtype: None
    """
    text = "\n".join(profile_it(make_tools(Calls()), ("doctor",)))
    assert "75.0%" in text


def test_unknown_overhead_is_said() -> None:
    """
    When the factor is unknown the heading says so.

    :returns: None. A pass means "overhead unknown" in the heading.
    :rtype: None
    """
    lines = profile_it(make_tools(Calls(), overhead=None), ("doctor",))
    assert "overhead unknown" in lines[1]


def test_a_tool_failure_exits_with_code_one() -> None:
    """
    A `PerfToolError` becomes a short error and exit code 1.

    :returns: None. A pass means exit code 1.
    :rtype: None
    """
    with pytest.raises(typer.Exit) as stop:
        profile_it(make_tools(Calls(), fail=True), ("doctor",))
    assert stop.value.exit_code == 1


def test_report_prints_the_stored_tables_per_command() -> None:
    """
    The report rebuilds both tables from the stored rows.

    :returns: None. A pass means the command, the stored factor and the
        two tables.
    :rtype: None
    """
    lines = report_it(make_rows())
    text = "\n".join(lines)
    assert "tune plan" in lines[1]
    assert "1.5x" in lines[1]
    assert "by own time" in text
    assert "by call count" in text


def test_report_passes_the_sha_to_the_tools() -> None:
    """
    The `--sha` option is what the tools read.

    :returns: None. A pass means the sha reached the read.
    :rtype: None
    """
    calls = Calls()
    report_it(make_rows(), sha="abc", calls=calls)
    assert calls.reads == ["abc"]


def test_report_filters_by_command_name() -> None:
    """
    Naming a command hides the others.

    :returns: None. A pass means only the named command is printed.
    :rtype: None
    """
    rows = make_rows("tune plan") + make_rows("doctor")
    text = "\n".join(report_it(rows, ("doctor",)))
    assert "doctor" in text
    assert "tune plan" not in text


def test_report_with_no_rows_says_how_to_make_some() -> None:
    """
    An empty file gives one helpful line.

    :returns: None. A pass means the hint names `perf profile`.
    :rtype: None
    """
    assert "perf profile" in "\n".join(report_it(()))


def test_report_refuses_an_unknown_command() -> None:
    """
    A name outside the list is an error.

    :returns: None. A pass means exit code 1.
    :rtype: None
    """
    with pytest.raises(typer.Exit) as stop:
        report_it(make_rows(), ("nope",))
    assert stop.value.exit_code == 1


def test_the_printed_tables_are_laid_out_exactly() -> None:
    """
    :returns: None. A pass means the whole output is the blank line, the
        heading, the two titles and the two tables with their columns
        aligned, the first column to the left and the rest to the right,
        and the share column named for what it divides.
    :rtype: None
    """
    lines = profile_it(make_tools(Calls()), ("doctor",))
    assert lines == [
        "",
        "doctor (1.45x overhead; ranks functions, not seconds)",
        "by own time (total 4.000 profiler s)",
        "function        ncalls   tottime s   cumtime s   share of time",
        "m/a.py:slow:3        2      3.0000      3.5000           75.0%",
        "m/b.py:busy:9       90      1.0000      1.0000           25.0%",
        "by call count",
        "function        ncalls   tottime s   cumtime s   share of calls",
        "m/b.py:busy:9       90      1.0000      1.0000            97.8%",
        "m/a.py:slow:3        2      3.0000      3.5000             2.2%",
    ]


def test_the_unknown_overhead_heading_is_whole() -> None:
    """
    :returns: None. A pass means the heading says the overhead is unknown
        in the same form as the known one.
    :rtype: None
    """
    lines = profile_it(make_tools(Calls(), overhead=None), ("doctor",))
    assert lines[1] == (
        "doctor (overhead unknown; ranks functions, not seconds)"
    )


def test_the_error_texts_of_profile_and_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means an unknown name lists the choices, a
        tool failure prints its own message, for both commands.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        profile_it(make_tools(Calls()), ("nope",))
    assert capsys.readouterr().err == (
        f"error: unknown command nope; use {perf_profile.COMMAND_NAMES}\n"
    )
    with pytest.raises(typer.Exit):
        profile_it(make_tools(Calls(), fail=True), ("doctor",))
    assert capsys.readouterr().err == "error: could not profile\n"

    def broken(wanted: str | None) -> tuple[ProfileCsvRow, ...]:
        del wanted
        raise PerfToolError("profile.csv is not readable")

    console = Console(file=StringIO())
    with pytest.raises(typer.Exit):
        perf_profile.report_profile_command(
            console, PerfProfileReportTools(broken), ()
        )
    assert capsys.readouterr().err == "error: profile.csv is not readable\n"


def test_the_report_with_no_rows_says_the_whole_hint() -> None:
    """
    :returns: None. A pass means the hint is the one sentence, alone.
    :rtype: None
    """
    assert report_it(()) == [
        "no profile rows; run `crisol perf profile` first"
    ]
