"""Tests for the empty packages the Phase 7 pieces build in.

Each parallel piece owns its own modules; the `__init__.py` of the shared
packages is created once, here, so no two pieces edit the same file.

The file is ordered constants, then tests.
"""

import importlib

import pytest

TUNING_PACKAGES = (
    "crisol.application.tuning",
    "crisol.infrastructure.sensors",
    "tests.unit.application.tuning",
)


@pytest.mark.parametrize("name", TUNING_PACKAGES)
def test_tuning_package_is_importable(name: str) -> None:
    """
    Each Phase 7 package exists and is a package.

    :param str name: The dotted name of the package.
    :returns: None. A pass means the import works and the module has a
        `__path__`, so it is a package and not a plain module.
    :rtype: None
    """
    module = importlib.import_module(name)

    assert hasattr(module, "__path__")
