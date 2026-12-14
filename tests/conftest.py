"""Shared fixtures: keep the developer's environment out of the tests."""

import os
from pathlib import Path

import pytest
import typer.rich_utils

ENV_PREFIX = "CRISOL_"
LIVE_SERVER_VARIABLE = "CRISOL_BASE_URL"
COLOUR_VARIABLES = ("FORCE_COLOR", "PY_COLORS", "GITHUB_ACTIONS")


@pytest.fixture(autouse=True)
def isolated_environment(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Remove every `CRISOL_*` variable, point the config home away and
    turn terminal colours off.

    Slow tests keep `CRISOL_BASE_URL`: it says where the live server is.

    :param pytest.FixtureRequest request: The running test's request.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory used as the config home.
    :returns: Nothing.
    :rtype: None
    """
    kept = LIVE_SERVER_VARIABLE if is_slow(request) else ""
    for name in list(os.environ):
        if name.startswith(ENV_PREFIX) and name != kept:
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    disable_terminal_colours(monkeypatch)


def disable_terminal_colours(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Make help and reply output plain text whatever the terminal or CI.

    Typer reads the colour variables once at import, so the module
    flag is patched as well as the environment.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing.
    :rtype: None
    """
    for name in COLOUR_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(typer.rich_utils, "FORCE_TERMINAL", False)


def is_slow(request: pytest.FixtureRequest) -> bool:
    """
    Say whether the running test carries the `slow` marker.

    :param pytest.FixtureRequest request: The running test's request.
    :returns: True for slow tests.
    :rtype: bool
    """
    return request.node.get_closest_marker("slow") is not None
