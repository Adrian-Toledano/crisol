"""Shared fixtures: keep the developer's environment out of the tests."""

import os
from pathlib import Path

import pytest
import typer.rich_utils

ENV_PREFIX = "CRISOL_"
LIVE_VARIABLES = (
    "CRISOL_BASE_URL",
    "CRISOL_LIVE_TTL_MODEL",
    "CRISOL_LIVE_TTL_BACKEND",
)
COLOUR_VARIABLES = ("FORCE_COLOR", "PY_COLORS", "GITHUB_ACTIONS")
HOME_VARIABLES = ("HOME", "USERPROFILE")
SANDBOXED_FOLDERS = (
    ("APPDATA", "appdata"),
    ("LOCALAPPDATA", "localappdata"),
    ("XDG_DATA_HOME", "xdg-data"),
    ("XDG_CACHE_HOME", "xdg-cache"),
)


@pytest.fixture(autouse=True)
def isolated_environment(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Remove every `CRISOL_*` variable, point the home and config folders
    under `tmp_path` and turn terminal colours off.

    Slow tests keep `LIVE_VARIABLES`: where the live server is and the
    opt-in inputs of the live ttl test.

    :param pytest.FixtureRequest request: The running test's request.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory used as the config home.
    :returns: Nothing.
    :rtype: None
    """
    kept = LIVE_VARIABLES if is_slow(request) else ()
    for name in list(os.environ):
        if name.startswith(ENV_PREFIX) and name not in kept:
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    sandbox_home(monkeypatch, tmp_path)
    disable_terminal_colours(monkeypatch)


def sandbox_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """
    Point the home and per-user folders under `tmp_path`.

    Nothing is created: a test that needs a directory makes it. This
    keeps `Path.home()` and the editor default paths off the real home.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: The test's empty directory.
    :returns: Nothing.
    :rtype: None
    """
    for name in HOME_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / "home"))
    for name, folder in SANDBOXED_FOLDERS:
        monkeypatch.setenv(name, str(tmp_path / folder))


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
