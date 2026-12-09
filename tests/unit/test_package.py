"""Smoke test: the package imports and its version matches the metadata."""

from importlib.metadata import version

import crisol


def test_package_version_matches_installed_distribution_metadata() -> None:
    """
    `crisol.__version__` equals the version pip/uv recorded for `crisol-ai`.

    :returns: Nothing. Passes when the two strings are equal.
    :rtype: None
    """
    assert crisol.__version__ == version("crisol-ai")
