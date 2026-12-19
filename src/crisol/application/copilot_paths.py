"""Where VS Code keeps `chatLanguageModels.json`.

A pure function: the edition, the platform and the environment are
parameters, so nothing real is read. Named VS Code profiles live under
`User/profiles/<id>/` and are not detected; use `--path` for them.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

FILE_NAME = "chatLanguageModels.json"


class VsCodeEdition(StrEnum):
    """
    A VS Code build with its own settings folder.
    """

    CODE = "code"
    INSIDERS = "insiders"
    VSCODIUM = "vscodium"


def copilot_config_path(
    edition: VsCodeEdition,
    platform: str,
    env: Mapping[str, str],
    home: Path,
) -> Path:
    """
    Build the default location of the file.

    :param VsCodeEdition edition: Which build.
    :param str platform: `sys.platform`: "win32", "darwin" or other.
    :param Mapping[str, str] env: The environment (`XDG_CONFIG_HOME`,
        `APPDATA`).
    :param Path home: The home directory.
    :returns: `<config dir>/<folder>/User/chatLanguageModels.json`.
    :rtype: Path
    """
    folders = {
        VsCodeEdition.CODE: "Code",
        VsCodeEdition.INSIDERS: "Code - Insiders",
        VsCodeEdition.VSCODIUM: "VSCodium",
    }
    base = config_dir(platform, env, home)
    return base / folders[edition] / "User" / FILE_NAME


def config_dir(platform: str, env: Mapping[str, str], home: Path) -> Path:
    """
    Pick the per-user config directory of a platform.

    :param str platform: `sys.platform`.
    :param Mapping[str, str] env: The environment.
    :param Path home: The home directory.
    :returns: `%APPDATA%` on Windows, `~/Library/Application Support` on
        macOS, else `$XDG_CONFIG_HOME` or `~/.config`.
    :rtype: Path
    """
    if platform.startswith("win"):
        appdata = env.get("APPDATA")
        return Path(appdata) if appdata else home / "AppData" / "Roaming"
    if platform == "darwin":
        return home / "Library" / "Application Support"
    xdg = env.get("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else home / ".config"
