"""Tests of the lazy `crisol.bootstrap` package facade.

The file is ordered tests only.
"""

import importlib
import inspect
import pkgutil
import subprocess
import sys

import pytest

from crisol import bootstrap


def test_every_listed_name_resolves_to_its_group_module() -> None:
    """
    Each name the facade lists is the object of its group module.

    :returns: None. A pass means no name is stale or points elsewhere.
    :rtype: None
    """
    for name, home in bootstrap.HOME_OF_NAME.items():
        module = importlib.import_module(f"crisol.bootstrap.{home}")
        assert getattr(bootstrap, name) is getattr(module, name)


def test_every_public_builder_of_a_group_module_is_listed() -> None:
    """
    A `build_*` function defined in a group module must be in the map.

    :returns: None. A pass means no builder is missing from
        `HOME_OF_NAME` or listed under another module's name.
    :rtype: None
    """
    homes = [
        info.name
        for info in pkgutil.iter_modules(bootstrap.__path__)
        if not info.ispkg
    ]
    for home in homes:
        module = importlib.import_module(f"crisol.bootstrap.{home}")
        for name, member in inspect.getmembers(module, inspect.isfunction):
            if (
                name.startswith("build_")
                and member.__module__ == module.__name__
            ):
                assert bootstrap.HOME_OF_NAME.get(name) == home, name


def test_an_unknown_name_raises_attribute_error() -> None:
    """
    A name no group module has is an `AttributeError`, not a silent None.

    :returns: None. A pass means the facade refuses unknown names.
    :rtype: None
    """
    with pytest.raises(AttributeError):
        bootstrap.build_nothing  # noqa: B018


def test_importing_the_facade_loads_no_group_module() -> None:
    """
    Importing `crisol.bootstrap` alone imports none of its group modules.

    :returns: None. A pass means a command pays only for its own wiring.
    :rtype: None
    """
    code = (
        "import sys, crisol.bootstrap\n"
        "prefix = 'crisol.bootstrap.'\n"
        "loaded = [n for n in sys.modules if n.startswith(prefix)]\n"
        "print(len(loaded))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "0"
