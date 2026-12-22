"""Tests that the two version literals agree.

The file is ordered constants, then tests.
"""

import tomllib
from pathlib import Path

import crisol

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_the_pyproject_version_equals_the_package_version() -> None:
    """
    `pyproject.toml` and `crisol.__version__` are edited by hand at each
    release; they must name the same version.

    :returns: None. A pass means the two strings are equal.
    :rtype: None
    """
    with PYPROJECT.open("rb") as stream:
        declared = tomllib.load(stream)["project"]["version"]
    assert declared == crisol.__version__
