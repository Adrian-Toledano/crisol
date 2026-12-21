"""`crisol perf`: time Crisol's own commands, the stack and the memory.

Four subcommands, each a thin wrapper: it builds the console and the
tools (a settings problem ends with a message and exit code 1) and calls
the plain function of its own module. Nothing here knows how a probe is
timed (ADR-0036). `run_in_process` is the entry the profiler calls to
run a `crisol` command line inside this process.

The file is ordered constants, then functions.
"""

import contextlib
import io
import os
from collections.abc import Iterator, Mapping, Sequence
from typing import Annotated

import typer
from rich.console import Console

from crisol.bootstrap.perf import build_perf_parts
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.entrypoints.cli.common import exit_with_error
from crisol.entrypoints.cli.help_texts import PERF_HELP
from crisol.entrypoints.cli.perf_compare import compare_command
from crisol.entrypoints.cli.perf_profile import (
    COMMAND_NAMES,
    profile_command,
    report_profile_command,
)
from crisol.entrypoints.cli.perf_report import report_command
from crisol.entrypoints.cli.perf_run import run_command
from crisol.entrypoints.cli.perf_tools import PerfTools, assemble_perf_tools

GROUP_HELP = "A probe group: cli, stack or memory; repeat for several."
GroupOption = Annotated[
    list[str] | None, typer.Option("--group", help=GROUP_HELP)
]
ShaOption = Annotated[
    str | None,
    typer.Option("--sha", help="The commit to show; default the latest run."),
]

perf_app = typer.Typer(no_args_is_help=True, help=PERF_HELP)


def load_tools() -> PerfTools:
    """
    Build the perf tools from the settings.

    :returns: The tools.
    :rtype: PerfTools
    :raises typer.Exit: With code 1 when the settings are invalid.
    """
    try:
        parts = build_perf_parts(load_settings(), run_in_process)
        return assemble_perf_tools(parts)
    except ConfigError as error:
        exit_with_error(str(error))


def run_in_process(argv: Sequence[str], env: Mapping[str, str]) -> None:
    """
    Run a `crisol` command line in this process, silently.

    The environment values are set only while the command runs, and what
    the command prints is dropped, so a profile table is not buried in
    the output of the profiled command.

    :param Sequence[str] argv: The arguments after `crisol`.
    :param Mapping[str, str] env: Environment values to set meanwhile.
    :returns: Nothing; the command ends the way a command line does, by
        raising `SystemExit`, which the profiler treats as its end.
    :rtype: None
    :raises SystemExit: When the command ends.
    """
    from crisol.entrypoints.cli.main import app

    sink = io.StringIO()
    with (
        patched_environment(env),
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        app(args=list(argv), prog_name="crisol")


@contextlib.contextmanager
def patched_environment(env: Mapping[str, str]) -> Iterator[None]:
    """
    Set environment values and put the old ones back afterwards.

    :param Mapping[str, str] env: The values to set.
    :returns: A context manager.
    :rtype: Iterator[None]
    """
    before = {name: os.environ.get(name) for name in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@perf_app.command(name="run")
def run_cli(
    group: GroupOption = None,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes", help="Do not ask first (needed without a terminal)."
        ),
    ] = False,
    repeats: Annotated[
        int | None,
        typer.Option("--repeats", min=1, help="Measured runs per probe."),
    ] = None,
) -> None:
    """
    Time the chosen probe groups, asking first.

    :param list[str] | None group: The groups; none means the default
        probes (help, version, imports and memory), which need neither
        the stack nor the GPU.
    :param bool yes: Skip the question.
    :param int | None repeats: Measured runs per probe, or None.
    :returns: Nothing. Prints one line per probe.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    run_command(
        Console(),
        load_tools().run,
        tuple(group or ()),
        yes=yes,
        repeats=repeats,
    )


@perf_app.command(name="report")
def report_cli(
    group: GroupOption = None,
    sha: ShaOption = None,
    baseline: Annotated[
        str | None,
        typer.Option("--baseline", help="The commit the ratio divides by."),
    ] = None,
    write_doc: Annotated[
        bool,
        typer.Option("--write-doc", help="Also write docs/perf-baseline.md."),
    ] = False,
    profile: Annotated[
        bool,
        typer.Option(
            "--profile", help="Show the stored function profiles instead."
        ),
    ] = False,
    command: Annotated[
        list[str] | None,
        typer.Option("--command", help="With --profile, a command to show."),
    ] = None,
) -> None:
    """
    Print one table per group, read only.

    :param list[str] | None group: The groups to show; none means all.
    :param str | None sha: The commit to show, or None for the latest.
    :param str | None baseline: The commit the ratio divides by.
    :param bool write_doc: Also write the baseline document.
    :param bool profile: Show the stored function profiles.
    :param list[str] | None command: With `profile`, the commands.
    :returns: Nothing. Prints the tables.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    tools = load_tools()
    if profile:
        names = tuple(command or ())
        report_profile_command(Console(), tools.profile_report, names, sha=sha)
        return
    report_command(
        Console(),
        tools.report,
        tuple(group or ()),
        sha=sha,
        baseline=baseline,
        write_doc=write_doc,
    )


@perf_app.command(name="compare")
def compare_cli(
    before: Annotated[str, typer.Argument(help="The first commit.")],
    after: Annotated[str, typer.Argument(help="The second commit.")],
    group: GroupOption = None,
) -> None:
    """
    Print the probes of two commits and which of them changed.

    :param str before: The first commit's git sha.
    :param str after: The second commit's git sha.
    :param list[str] | None group: The groups to show; none means all.
    :returns: Nothing. Prints one table per group.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    compare_command(
        Console(), load_tools().compare, before, after, tuple(group or ())
    )


@perf_app.command(name="profile")
def profile_cli(
    commands: Annotated[
        list[str] | None,
        typer.Argument(
            help=f"What to profile, one of {COMMAND_NAMES}; none means all."
        ),
    ] = None,
) -> None:
    """
    Profile commands in process and print the slowest functions.

    :param list[str] | None commands: The commands, or None for all.
    :returns: Nothing. Prints two tables per command.
    :rtype: None
    :raises typer.Exit: With code 1 on a problem.
    """
    profile_command(Console(), load_tools().profile, tuple(commands or ()))
