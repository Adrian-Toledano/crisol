"""Tests of the lazy `crisol.bootstrap` package facade.

The file is ordered tests only.
"""

import ast
import importlib
import inspect
import pathlib
import pkgutil
import subprocess
import sys

import pytest

from crisol import bootstrap

GROUP_MODULES = (
    "container",
    "models",
    "perf",
    "ports",
    "runtime",
    "tune",
    "ui",
    "doctor_sources",
)

# mutmut rewrites each mutated module and adds trampoline names to it
# (`x_build_*__mutmut_*`, `xǁ...`, `mutants_*`). They are not part of
# the facade, so the listing test ignores them.
MUTMUT_PREFIXES = ("x_", "xǁ", "mutants")


def is_mutmut_name(name: str) -> bool:
    """
    Tell whether mutmut added the name to a mutated module.

    :param str name: A top-level name of a group module.
    :returns: True for names that contain `mutmut` or start with a
        mutmut prefix.
    :rtype: bool
    """
    return "mutmut" in name or name.startswith(MUTMUT_PREFIXES)


def public_names_defined_in(home: str) -> set[str]:
    """
    List the public names a group module defines itself.

    :param str home: The module name under `crisol.bootstrap`.
    :returns: The functions, classes and constants it assigns at top
        level, without a leading underscore; imported names are left out.
    :rtype: set[str]
    """
    module = importlib.import_module(f"crisol.bootstrap.{home}")
    assert module.__file__ is not None
    with pathlib.Path(module.__file__).open(encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {
                target.id
                for target in node.targets
                if isinstance(target, ast.Name)
            }
        elif isinstance(node, ast.AnnAssign) and isinstance(
            node.target, ast.Name
        ):
            names.add(node.target.id)
    return {
        name
        for name in names
        if not name.startswith("_") and not is_mutmut_name(name)
    }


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


def test_the_facade_lists_exactly_the_public_names_of_its_groups() -> None:
    """
    The map holds every public name the group modules define, no more.

    :returns: None. A pass means no public name is missing, none is
        stale, and each is filed under the module that defines it.
    :rtype: None
    """
    defined = {
        name: home
        for home in GROUP_MODULES
        for name in public_names_defined_in(home)
    }
    assert defined == bootstrap.HOME_OF_NAME


def test_an_unknown_name_raises_attribute_error() -> None:
    """
    A name no group module has is an `AttributeError`, not a silent None.

    :returns: None. A pass means the facade refuses unknown names.
    :rtype: None
    """
    with pytest.raises(AttributeError) as caught:
        bootstrap.build_nothing  # noqa: B018
    assert str(caught.value) == (
        "module 'crisol.bootstrap' has no attribute 'build_nothing'"
    )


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
        timeout=60,
    )
    assert result.stdout.strip() == "0"
