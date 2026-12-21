"""Test helper: patch a name of the wiring wherever it is used.

The file is ordered constants, functions.
"""

import importlib
import pkgutil
from types import ModuleType

import pytest

import crisol.bootstrap as bootstrap_root


def patch_bootstrap(
    monkeypatch: pytest.MonkeyPatch, name: str, value: object
) -> None:
    """
    Replace `name` in every wiring module that holds it.

    A call site looks the name up in its own module, so the patch must
    reach each module that imported it, whatever the module layout.

    :param pytest.MonkeyPatch monkeypatch: The fixture that undoes it.
    :param str name: The module-level name to replace.
    :param object value: The replacement.
    :returns: Nothing.
    :rtype: None
    :raises AttributeError: If no wiring module has that name.
    """
    holders = [module for module in wiring_modules() if name in vars(module)]
    if not holders:
        raise AttributeError(f"no bootstrap module has the name {name!r}")
    for module in holders:
        monkeypatch.setattr(module, name, value)


def wiring_modules() -> list[ModuleType]:
    """
    List the wiring module, or every module of the wiring package.

    :returns: The modules, the package or module first.
    :rtype: list[ModuleType]
    """
    modules = [bootstrap_root]
    path = getattr(bootstrap_root, "__path__", None)
    if path is None:
        return modules
    prefix = f"{bootstrap_root.__name__}."
    for info in pkgutil.iter_modules(path, prefix):
        modules.append(importlib.import_module(info.name))
    return modules
