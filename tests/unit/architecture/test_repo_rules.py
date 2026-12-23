"""
Tests for two prose rules of CLAUDE.md that no other tool enforces.

Each rule is a function that returns the offenders. It is run on the real
repository and on a fake one that holds an offender, so a guard that stops
finding anything fails too.

The file is ordered constants, then functions, then tests.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BANNED_PACKAGES = ("torch", "transformers", "unsloth")


def find_web_assets(source_dir: Path) -> list[str]:
    """
    List the web asset files under a directory, at any depth.

    Web assets are HTML, CSS, JavaScript and TypeScript files, including the
    `.htm`, `.mjs`, `.cjs`, `.jsx` and `.tsx` variants. The suffix is
    compared without regard to case.

    :param Path source_dir: The directory to search.
    :returns: The offending paths relative to `source_dir`, sorted.
    :rtype: list[str]
    """
    web_suffixes = {
        ".cjs",
        ".css",
        ".htm",
        ".html",
        ".js",
        ".jsx",
        ".mjs",
        ".ts",
        ".tsx",
    }
    return sorted(
        path.relative_to(source_dir).as_posix()
        for path in source_dir.rglob("*")
        if path.is_file()
        if path.suffix.lower() in web_suffixes
    )


def find_banned_in_pyproject(pyproject_text: str) -> list[str]:
    """
    List the banned packages that a `pyproject.toml` asks for.

    :param str pyproject_text: The content of the file.
    :returns: The banned package names, normalised and sorted.
    :rtype: list[str]
    :raises tomllib.TOMLDecodeError: If the text is not valid TOML.
    """
    document = tomllib.loads(pyproject_text)
    requirements = read_requirements(document)
    names = [read_requirement_name(each) for each in requirements]
    return select_banned(names)


def read_requirements(document: dict[str, Any]) -> list[str]:
    """
    Collect every requirement string of a parsed `pyproject.toml`.

    :param dict[str, Any] document: The parsed file.
    :returns: The project dependencies, every optional dependency group,
        every dependency group and the build requirements. The
        `include-group` tables of a dependency group are left out.
    :rtype: list[str]
    """
    project = document.get("project", {})
    groups = [
        project.get("dependencies", []),
        *project.get("optional-dependencies", {}).values(),
        *document.get("dependency-groups", {}).values(),
        document.get("build-system", {}).get("requires", []),
    ]
    return [
        entry for group in groups for entry in group if isinstance(entry, str)
    ]


def read_requirement_name(requirement: str) -> str:
    """
    Take the package name from a PEP 508 requirement.

    :param str requirement: For example `Torch[cuda] >=2`.
    :returns: The name as written, without extras, version or marker.
    :rtype: str
    """
    leading_name = r"\s*([A-Za-z0-9._-]*)"
    found = re.match(leading_name, requirement)
    assert found is not None, "the pattern also matches nothing"
    return found[1]


def select_banned(names: list[str]) -> list[str]:
    """
    Keep the banned names, comparing them as PEP 503 does.

    :param list[str] names: Package names in any spelling.
    :returns: The banned ones, normalised, sorted and without repeats.
    :rtype: list[str]
    """
    normalised = {re.sub(r"[-_.]+", "-", name).lower() for name in names}
    return sorted(normalised.intersection(BANNED_PACKAGES))


def find_banned_in_lock(lock_text: str) -> list[str]:
    """
    List the banned packages that a `uv.lock` resolves, direct or not.

    :param str lock_text: The content of the file.
    :returns: The banned package names, normalised and sorted.
    :rtype: list[str]
    :raises tomllib.TOMLDecodeError: If the text is not valid TOML.
    """
    packages = tomllib.loads(lock_text).get("package", [])
    return select_banned([package["name"] for package in packages])


def test_the_real_src_holds_no_web_assets() -> None:
    """
    Crisol ships no web interface of its own.

    :returns: None. A pass means no web asset file exists under `src/`.
    :rtype: None
    """
    assert find_web_assets(REPO_ROOT / "src") == []


def test_web_assets_are_found_at_any_depth_and_in_any_case(
    tmp_path: Path,
) -> None:
    """
    The guard reports every web suffix and leaves other files alone.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: None. A pass means exactly the web asset files are listed.
    :rtype: None
    """
    offenders = [
        "a/b/c/app.JS",
        "a/index.html",
        "a/old.htm",
        "a/style.Css",
        "module.cjs",
        "module.mjs",
        "view.jsx",
        "view.ts",
        "view.tsx",
    ]
    allowed = ["a/code.py", "a/data.json", "a/html.py", "notes.md"]
    for relative_path in offenders + allowed:
        target = tmp_path / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("")

    assert find_web_assets(tmp_path) == offenders


def test_the_real_pyproject_asks_for_no_banned_package() -> None:
    """
    No group of `pyproject.toml` names torch, transformers or unsloth.

    :returns: None. A pass means no requirement of any group is banned.
    :rtype: None
    """
    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text()

    assert find_banned_in_pyproject(pyproject_text) == []


def test_the_real_lock_resolves_no_banned_package() -> None:
    """
    No dependency of a dependency brings torch, transformers or unsloth.

    :returns: None. A pass means no package in `uv.lock` is banned.
    :rtype: None
    """
    lock_text = (REPO_ROOT / "uv.lock").read_text()

    assert find_banned_in_lock(lock_text) == []


@pytest.mark.parametrize(
    "pyproject_text",
    [
        '[project]\ndependencies = ["torch>=2"]',
        '[project.optional-dependencies]\nx = ["Torch[cuda] ==2.0"]',
        '[dependency-groups]\ndev = [{include-group = "a"}, "torch"]',
        '[build-system]\nrequires = ["torch@https://example.org/t.whl"]',
    ],
)
def test_a_banned_requirement_is_found_in_every_pyproject_group(
    pyproject_text: str,
) -> None:
    """
    The guard reads all four places that can ask for a package.

    :param str pyproject_text: A file with one banned requirement.
    :returns: None. A pass means the requirement is reported.
    :rtype: None
    """
    assert find_banned_in_pyproject(pyproject_text) == ["torch"]


def test_only_the_banned_names_are_reported() -> None:
    """
    Every banned name is reported; names that only contain one are not.

    :returns: None. A pass means exactly the three banned names are listed.
    :rtype: None
    """
    pyproject_text = (
        "[project]\n"
        'dependencies = ["UnSloth", "Transformers; os_name == \'posix\'",'
        ' "torch", "torchvision", "sentence-transformers", "httpx"]'
    )

    found = find_banned_in_pyproject(pyproject_text)

    assert found == ["torch", "transformers", "unsloth"]


def test_a_banned_package_in_the_lock_is_found() -> None:
    """
    The guard reads the package names of the lock, not their dependencies.

    :returns: None. A pass means only the banned package is reported.
    :rtype: None
    """
    lock_text = '[[package]]\nname = "httpx"\n[[package]]\nname = "Unsloth"\n'

    assert find_banned_in_lock(lock_text) == ["unsloth"]
