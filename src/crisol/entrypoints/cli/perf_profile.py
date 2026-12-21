"""`crisol perf profile` and `crisol perf report --profile`.

Both commands work on a tools bundle, so they do not know how a command
is profiled or where the rows are kept. `perf profile` runs the chosen
commands (none uses the GPU), saves every function to `profile.csv` and
prints two tables per command: the top functions by own time and by call
count. `perf report --profile` prints the same tables from the stored
rows.

The profiler slows the command, so the heading names the overhead factor
and says the tables rank functions and are not seconds; the real seconds
come from the timing probes.

The `perf` group (integration) builds the tools and wraps these functions
in Typer commands.

The file is ordered constants, classes, then functions.
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich.console import Console
from rich.table import Table

from crisol.application.perf.profile import (
    ProfileRow,
    ProfileTables,
    build_tables,
)
from crisol.application.perf.profile_csv import ProfileCsvRow
from crisol.domain.perf import FunctionProfile
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.perf_run import PerfToolError
from crisol.entrypoints.cli.tune_run import say

HEADERS = ("function", "ncalls", "tottime s", "cumtime s", "share")
LEFT_COLUMNS = (0,)


@dataclass(frozen=True, slots=True)
class ProfiledCommand:
    """
    One command that `perf profile` can profile.

    :ivar str name: The name the user types, such as `tune plan`.
    :ivar tuple[str, ...] arguments: The arguments after `crisol`; empty
        for the test suite.
    :ivar bool in_process: True when the command runs inside this
        process under `cProfile`; False for the test suite, which is
        profiled around pytest (`python -m cProfile`).
    """

    name: str
    arguments: tuple[str, ...]
    in_process: bool = True


PROFILED_COMMANDS = (
    ProfiledCommand("help", ("--help",)),
    ProfiledCommand("doctor", ("doctor",)),
    ProfiledCommand("connect continue", ("connect", "continue")),
    ProfiledCommand("tune plan", ("tune", "plan")),
    ProfiledCommand("tune report", ("tune", "report")),
    ProfiledCommand("bench report", ("bench", "report")),
    ProfiledCommand("bench eval report", ("bench", "eval", "report")),
    ProfiledCommand("tests", (), in_process=False),
)
COMMAND_NAMES = tuple(command.name for command in PROFILED_COMMANDS)


@dataclass(frozen=True, slots=True)
class PerfProfileTools:
    """
    What `perf profile` needs from the application layer.

    :ivar Callable[[ProfiledCommand], tuple[FunctionProfile, ...]] run:
        Profile one command and return every function seen.
    :ivar Callable[[ProfiledCommand], float | None] overhead: The factor
        by which the profiler slows this command, or None when unknown.
    :ivar Callable[[str, tuple[FunctionProfile, ...], float | None],
        None] save: Append the functions of a command to `profile.csv`
        with the overhead factor.
    """

    run: Callable[[ProfiledCommand], tuple[FunctionProfile, ...]]
    overhead: Callable[[ProfiledCommand], float | None]
    save: Callable[[str, tuple[FunctionProfile, ...], float | None], None]


@dataclass(frozen=True, slots=True)
class PerfProfileReportTools:
    """
    What `perf report --profile` needs from the application layer.

    :ivar Callable[[str | None], tuple[ProfileCsvRow, ...]] read: The
        rows of the run tagged with this git sha, or of the latest run of
        each command when None. Empty when there are none.
    """

    read: Callable[[str | None], tuple[ProfileCsvRow, ...]]


def profile_command(
    console: Console,
    tools: PerfProfileTools,
    names: tuple[str, ...] = (),
) -> None:
    """
    Profile the chosen commands, save them and print their tables.

    :param Console console: Where output goes.
    :param PerfProfileTools tools: The perf tools.
    :param tuple[str, ...] names: The commands to profile; empty means
        all of them.
    :returns: Nothing. Prints two tables per command.
    :rtype: None
    :raises typer.Exit: With code 1 on an unknown command or a
        `PerfToolError`.
    """
    chosen = choose(names)
    try:
        for command in chosen:
            profile_one(console, tools, command)
    except PerfToolError as error:
        exit_with_error(str(error))


def report_profile_command(
    console: Console,
    tools: PerfProfileReportTools,
    names: tuple[str, ...] = (),
    *,
    sha: str | None = None,
) -> None:
    """
    Print the stored profile tables, read only.

    :param Console console: Where output goes.
    :param PerfProfileReportTools tools: The perf tools.
    :param tuple[str, ...] names: The commands to show; empty means all.
    :param str | None sha: The run to print, or None for the latest run
        of each command.
    :returns: Nothing. Prints two tables per command.
    :rtype: None
    :raises typer.Exit: With code 1 on an unknown command or a
        `PerfToolError`.
    """
    chosen = choose(names)
    try:
        rows = tools.read(sha)
    except PerfToolError as error:
        exit_with_error(str(error))
    by_command: dict[str, list[ProfileCsvRow]] = defaultdict(list)
    for row in rows:
        by_command[row.command].append(row)
    shown = [c for c in chosen if c.name in by_command]
    if not shown:
        say(console, "no profile rows; run `crisol perf profile` first")
    for command in shown:
        stored = by_command[command.name]
        functions = tuple(row.function for row in stored)
        print_tables(
            console, command.name, functions, stored[0].overhead_factor
        )


def choose(names: tuple[str, ...]) -> tuple[ProfiledCommand, ...]:
    """
    Resolve the names to commands, in list order.

    :param tuple[str, ...] names: The names asked for, may be empty.
    :returns: Every command when empty, else the named ones.
    :rtype: tuple[ProfiledCommand, ...]
    :raises typer.Exit: With code 1 on a name that is not in the list.
    """
    for name in names:
        if name not in COMMAND_NAMES:
            exit_with_error(f"unknown command {name}; use {COMMAND_NAMES}")
    if not names:
        return PROFILED_COMMANDS
    return tuple(c for c in PROFILED_COMMANDS if c.name in names)


def profile_one(
    console: Console, tools: PerfProfileTools, command: ProfiledCommand
) -> None:
    """
    Profile one command, save it and print its tables.

    :param Console console: Where output goes.
    :param PerfProfileTools tools: The perf tools.
    :param ProfiledCommand command: The command.
    :returns: Nothing.
    :rtype: None
    :raises PerfToolError: If a tool fails.
    """
    functions = tools.run(command)
    factor = tools.overhead(command)
    tools.save(command.name, functions, factor)
    print_tables(console, command.name, functions, factor)


def print_tables(
    console: Console,
    name: str,
    functions: Sequence[FunctionProfile],
    overhead_factor: float | None,
) -> None:
    """
    Print the heading and the two tables of one command.

    :param Console console: Where output goes.
    :param str name: The command name.
    :param Sequence[FunctionProfile] functions: Every function seen.
    :param float | None overhead_factor: The profiling slowdown, or None.
    :returns: Nothing.
    :rtype: None
    """
    tables = build_tables(functions, overhead_factor)
    say(console, "")
    say(console, heading(name, tables))
    say(console, f"by own time (total {tables.total_s:.3f} profiler s)")
    print_table(console, tables.by_own_time, "time")
    say(console, "by call count")
    print_table(console, tables.by_calls, "calls")


def heading(name: str, tables: ProfileTables) -> str:
    """
    Write the heading, with the profiling overhead beside it.

    :param str name: The command name.
    :param ProfileTables tables: The tables of the command.
    :returns: The heading text.
    :rtype: str
    """
    factor = tables.overhead_factor
    cost = "overhead unknown" if factor is None else f"{factor:g}x overhead"
    return f"{name} ({cost}; ranks functions, not seconds)"


def print_table(
    console: Console, rows: Sequence[ProfileRow], share_of: str
) -> None:
    """
    Print one table of top functions.

    :param Console console: Where output goes.
    :param Sequence[ProfileRow] rows: The rows, in order.
    :param str share_of: `time` or `calls`, for the share header.
    :returns: Nothing.
    :rtype: None
    """
    table = Table(box=None, pad_edge=False, padding=(0, 1, 0, 2))
    for position, header in enumerate(HEADERS):
        label = f"share of {share_of}" if header == "share" else header
        table.add_column(
            label, justify="left" if position in LEFT_COLUMNS else "right"
        )
    for row in rows:
        table.add_row(*row_cells(row))
    console.print(table)


def row_cells(row: ProfileRow) -> tuple[str, ...]:
    """
    Write the cells of one row.

    :param ProfileRow row: The row.
    :returns: Label, calls, own time, cumulative time and share.
    :rtype: tuple[str, ...]
    """
    function = row.function
    return (
        function.label,
        str(function.ncalls),
        f"{function.tottime:.4f}",
        f"{function.cumtime:.4f}",
        f"{row.share * 100:.1f}%",
    )
