"""Tests that unit tests start without the developer's environment."""

import os
from pathlib import Path

from crisol.config.settings import default_config_path


def test_no_crisol_variable_reaches_a_test() -> None:
    """
    Check the shared fixture clears every `CRISOL_*` variable.

    :returns: None; a pass means no such variable is set.
    :rtype: None
    """
    leaked = [name for name in os.environ if name.startswith("CRISOL_")]
    assert leaked == []


def test_default_config_path_is_not_the_real_home(tmp_path: Path) -> None:
    """
    Check the default config path points away from the user's home.

    :param Path tmp_path: Per-test directory.
    :returns: None; a pass means the path is under the test directory.
    :rtype: None
    """
    assert tmp_path in default_config_path().parents
