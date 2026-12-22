"""Tests for the root of the `crisol` command line.

The root only registers subcommands. Phase 0 has one, `version`.

The file is ordered constants, functions, then tests.
"""

from importlib.metadata import entry_points

import typer.main
from typer._click.core import Command
from typer.core import TyperGroup
from typer.testing import CliRunner

import crisol
from crisol.entrypoints.cli.main import app
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE

RUNNER = CliRunner()
RAW_REST_FIELDS = (":param", ":returns:", ":rtype:", ":raises")


def help_text() -> str:
    """
    Return the output of `crisol --help` without colour codes.

    CI forces colour on, which wraps words in escape codes. Removing them
    makes the text the same wherever the tests run.

    :returns: The help text as plain characters.
    :rtype: str
    """
    result = RUNNER.invoke(app, ["--help"])
    assert result.exit_code == 0
    return ANSI_ESCAPE.sub("", result.output)


def command_paths(
    command: Command, path: tuple[str, ...] = ()
) -> list[tuple[str, ...]]:
    """
    List the argument path of a command and of all its subcommands.

    :param Command command: The command or group to walk.
    :param tuple[str, ...] path: The names leading to this command.
    :returns: This path followed by the paths of every descendant.
    :rtype: list[tuple[str, ...]]
    """
    paths = [path]
    if isinstance(command, TyperGroup):
        for name, child in command.commands.items():
            paths.extend(command_paths(child, (*path, name)))
    return paths


def test_version_prints_the_package_version() -> None:
    """
    `crisol version` prints the name and the installed version.

    :returns: Nothing. Passes when the exit code is 0 and the output is
        exactly "crisol <version>".
    :rtype: None
    """
    result = RUNNER.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output == f"crisol {crisol.__version__}\n"


def test_root_version_option_matches_the_version_command() -> None:
    """
    `crisol --version` prints exactly what `crisol version` prints.

    :returns: Nothing. Passes when the exit code is 0 and the output is
        "crisol <version>".
    :rtype: None
    """
    result = RUNNER.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output == f"crisol {crisol.__version__}\n"


def test_help_lists_the_version_command() -> None:
    """
    `crisol --help` shows the commands that exist.

    :returns: Nothing. Passes when the help text shows "version".
    :rtype: None
    """
    assert "version" in help_text()


def test_help_lists_the_runtime_group() -> None:
    """
    `crisol --help` shows the `runtime` group.

    :returns: Nothing. Passes when the help text shows "runtime".
    :rtype: None
    """
    assert "runtime" in help_text()


def test_help_offers_shell_completion() -> None:
    """
    The root command offers the options that set up shell completion.

    :returns: Nothing. Passes when `--help` lists `--install-completion` and
        `--show-completion`.
    :rtype: None
    """
    text = help_text()
    assert "--install-completion" in text
    assert "--show-completion" in text


def test_unknown_command_fails() -> None:
    """
    A command that does not exist is an error, not a silent success.

    :returns: Nothing. Passes when the exit code is not 0.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["no-such-command"])
    assert result.exit_code != 0


def test_crisol_script_points_at_the_app() -> None:
    """
    The installed `crisol` command loads this very `app` object.

    Guards the entry point declared in pyproject.toml against a rename.

    :returns: Nothing. Passes when the `crisol` console script loads `app`.
    :rtype: None
    """
    scripts = entry_points(group="console_scripts", name="crisol")
    assert [script.load() for script in scripts] == [app]


def test_every_help_hides_the_raw_rest_fields() -> None:
    """
    `--help` of every command shows its summary, not the docstring fields.

    :returns: Nothing. Passes when no command or subcommand prints
        `:param`, `:returns:`, `:rtype:` or `:raises` in its help.
    :rtype: None
    """
    paths = command_paths(typer.main.get_command(app))
    assert len(paths) > 10
    for path in paths:
        result = RUNNER.invoke(app, [*path, "--help"])
        text = ANSI_ESCAPE.sub("", result.output)
        assert result.exit_code == 0, path
        for field in RAW_REST_FIELDS:
            assert field not in text, (path, field)
