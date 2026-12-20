"""Tests for the empty perf package and command group shell.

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


def test_perf_group_is_empty_and_not_registered() -> None:
    """
    The group shell has no commands and the main app does not know it.

    :returns: None. A pass means no commands, and the root help omits it.
    :rtype: None
    """
    result = CliRunner().invoke(app, ["--help"])

    assert isinstance(perf_app, typer.Typer)
    assert perf_app.registered_commands == []
    assert perf_app.registered_groups == []
    assert " perf " not in result.output
