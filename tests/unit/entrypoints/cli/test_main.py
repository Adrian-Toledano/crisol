"""Tests for the root of the `crisol` command line.

The root only registers subcommands. Phase 0 has one, `version`.

The file is ordered constants, then tests.
"""

from importlib.metadata import entry_points

from typer.testing import CliRunner

import crisol
from crisol.entrypoints.cli.main import app

RUNNER = CliRunner()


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


def test_help_lists_the_version_command() -> None:
    """
    `crisol --help` shows the commands that exist.

    :returns: Nothing. Passes when the exit code is 0 and "version" is shown.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "version" in result.output


def test_help_offers_shell_completion() -> None:
    """
    The root command offers the options that set up shell completion.

    :returns: Nothing. Passes when `--help` lists `--install-completion` and
        `--show-completion`.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["--help"])
    assert "--install-completion" in result.output
    assert "--show-completion" in result.output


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
