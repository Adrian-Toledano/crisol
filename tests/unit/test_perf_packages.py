"""Tests for the perf package and the registered command group.

The file is ordered tests only.
"""

import importlib

import typer
from typer.testing import CliRunner

from crisol.entrypoints.cli.main import app
from crisol.entrypoints.cli.perf import perf_app


def test_perf_application_package_is_importable() -> None:
    """
    The perf application package exists and is a package.

    :returns: None. A pass means the module has a `__path__`.
    :rtype: None
    """
    module = importlib.import_module("crisol.application.perf")

    assert hasattr(module, "__path__")


def test_perf_group_is_registered_with_its_commands() -> None:
    """
    The group has its four commands and the main app lists it.

    :returns: None. A pass means run, report, compare and profile are
        registered and the root help names the group.
    :rtype: None
    """
    result = CliRunner().invoke(app, ["--help"])
    names = {command.name for command in perf_app.registered_commands}

    assert isinstance(perf_app, typer.Typer)
    assert names == {"run", "report", "compare", "profile"}
    assert " perf " in result.output
