"""Tests for finding VS Code's chatLanguageModels.json.

No real home directory or environment is read: every input is a parameter.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.editors import VsCodeEdition
from crisol.infrastructure.editors.copilot_editor import copilot_config_path

HOME = Path("/home/example")
FILE = "chatLanguageModels.json"


@pytest.mark.parametrize(
    ("edition", "folder"),
    [
        (VsCodeEdition.CODE, "Code"),
        (VsCodeEdition.INSIDERS, "Code - Insiders"),
        (VsCodeEdition.VSCODIUM, "VSCodium"),
    ],
)
def test_linux_uses_the_home_config_dir(
    edition: VsCodeEdition, folder: str
) -> None:
    """
    Linux without XDG_CONFIG_HOME uses `~/.config/<folder>/User`.

    :param VsCodeEdition edition: The edition.
    :param str folder: Its config folder name.
    :returns: None; a pass means the path is built from home.
    :rtype: None
    """
    path = copilot_config_path(edition, "linux", {}, HOME)
    assert path == HOME / ".config" / folder / "User" / FILE


def test_linux_honours_xdg_config_home() -> None:
    """
    Linux with XDG_CONFIG_HOME uses it instead of `~/.config`.

    :returns: None; a pass means the XDG directory is the base.
    :rtype: None
    """
    env = {"XDG_CONFIG_HOME": "/xdg"}
    path = copilot_config_path(VsCodeEdition.CODE, "linux", env, HOME)
    assert path == Path("/xdg/Code/User") / FILE


def test_linux_ignores_an_empty_xdg_config_home() -> None:
    """
    An empty XDG_CONFIG_HOME counts as unset.

    :returns: None; a pass means the home default is used.
    :rtype: None
    """
    env = {"XDG_CONFIG_HOME": ""}
    path = copilot_config_path(VsCodeEdition.CODE, "linux", env, HOME)
    assert path == HOME / ".config" / "Code" / "User" / FILE


def test_macos_uses_application_support() -> None:
    """
    macOS uses `~/Library/Application Support/<folder>/User`.

    :returns: None; a pass means the Library path is built.
    :rtype: None
    """
    path = copilot_config_path(VsCodeEdition.INSIDERS, "darwin", {}, HOME)
    base = HOME / "Library" / "Application Support"
    assert path == base / "Code - Insiders" / "User" / FILE


def test_windows_uses_appdata() -> None:
    """
    Windows uses %APPDATA%.

    :returns: None; a pass means APPDATA is the base.
    :rtype: None
    """
    env = {"APPDATA": "/appdata"}
    path = copilot_config_path(VsCodeEdition.VSCODIUM, "win32", env, HOME)
    assert path == Path("/appdata") / "VSCodium" / "User" / FILE


def test_windows_without_appdata_falls_back_to_roaming() -> None:
    """
    Windows without APPDATA uses `~/AppData/Roaming`.

    :returns: None; a pass means the roaming folder under home is used.
    :rtype: None
    """
    path = copilot_config_path(VsCodeEdition.CODE, "win32", {}, HOME)
    assert path == HOME / "AppData" / "Roaming" / "Code" / "User" / FILE
