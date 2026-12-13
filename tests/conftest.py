"""Shared fixtures: keep the developer's environment out of the tests."""

import os
from pathlib import Path

import pytest

ENV_PREFIX = "CRISOL_"
LIVE_SERVER_VARIABLE = "CRISOL_BASE_URL"


@pytest.fixture(autouse=True)
def isolated_environment(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Remove every `CRISOL_*` variable and point the config home away.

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


def is_slow(request: pytest.FixtureRequest) -> bool:
    """
    Say whether the running test carries the `slow` marker.

    :param pytest.FixtureRequest request: The running test's request.
    :returns: True for slow tests.
    :rtype: bool
    """
    return request.node.get_closest_marker("slow") is not None
