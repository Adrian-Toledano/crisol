from importlib.metadata import version

import crisol


def test_package_version_matches_installed_distribution_metadata() -> None:
    assert crisol.__version__ == version("crisol-ai")
