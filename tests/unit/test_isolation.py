"""The test environment never points at the developer's real home."""

import os
from collections.abc import Mapping
from pathlib import Path

import pytest

from crisol.domain.editors import VsCodeEdition
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration

HOME_VARIABLES = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
CONFIG_VARIABLES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")
PLATFORMS = ("linux", "darwin", "win32")


def test_home_variables_point_under_tmp_path(tmp_path: Path) -> None:
    """
    Every home variable lives under the test's temporary directory.

    :param Path tmp_path: The test's temporary directory.
    :returns: Nothing. Passes when no variable leaves `tmp_path`.
    :rtype: None
    """
    for name in HOME_VARIABLES + CONFIG_VARIABLES:
        assert Path(os.environ[name]).is_relative_to(tmp_path), name
    assert Path.home().is_relative_to(tmp_path)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_editor_default_paths_stay_under_tmp_path(
    platform: str, tmp_path: Path
) -> None:
    """
    The default file of each editor, on each platform, is a temp path.

    :param str platform: The simulated `sys.platform`.
    :param Path tmp_path: The test's temporary directory.
    :returns: Nothing. Passes when both defaults are under `tmp_path`.
    :rtype: None
    """
    env: Mapping[str, str] = os.environ
    for editor in (CopilotIntegration(), ContinueIntegration()):
        found = editor.locate(VsCodeEdition.CODE, platform, env, Path.home())
        assert found.is_relative_to(tmp_path), (platform, found)
