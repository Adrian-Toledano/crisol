"""Tests for the architecture rules of ADR-0002.

The rules live as import-linter contracts in the `[tool.importlinter]`
section of `pyproject.toml`. These tests check two things:

1. The real codebase obeys the contracts.
2. The contracts actually catch violations. A contract that never fails
   protects nothing, so each forbidden import is planted in a throwaway
   project and must make the linter fail.

The file is ordered classes, then functions, then tests.
"""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
LINT_IMPORTS_EXECUTABLE = Path(sys.executable).parent / "lint-imports"
LAYER_PACKAGES = (
    "domain",
    "application",
    "infrastructure",
    "entrypoints",
    "config",
)
LINTER_SECTION_HEADER = "[tool.importlinter]"


@dataclass(frozen=True, slots=True)
class LinterOutcome:
    """
    What running `lint-imports` produced.

    Attributes:
        contracts_hold (bool): True when the linter exited with code 0, that
            is, every contract was kept.
        report (str): Everything the linter printed (stdout then stderr),
            kept so a failing assertion can show why.
    """

    contracts_hold: bool
    report: str


def read_linter_section_of_real_pyproject() -> str:
    """
    Return the text of `pyproject.toml` from `[tool.importlinter]` to the end.

    The section must stay last in the file, so everything after the header
    belongs to it.

    Args:
        None.

    Returns:
        str: The text of the repository's `pyproject.toml`, starting at the
            `[tool.importlinter]` header and running to the end of the file.

    Raises:
        ValueError: If the header is not found in `pyproject.toml`.
    """
    text = (REPO_ROOT / "pyproject.toml").read_text()
    return text[text.index(LINTER_SECTION_HEADER) :]


def write_project_with_one_import(
    project_dir: Path, layer: str, import_statement: str
) -> None:
    """
    Create a minimal `crisol` project in `project_dir` containing one import.

    The project has the same layer packages as the real one and the real
    contracts. A module named `offender.py` is added to `layer` with
    `import_statement` as its only content.

    Args:
        project_dir (Path): An existing, empty directory to build the project
            in, normally pytest's `tmp_path`.
        layer (str): The layer package that receives the offending module. One
            of `LAYER_PACKAGES`, for example "domain".
        import_statement (str): One line of Python, for example
            "import httpx". It is written to the module as is.

    Returns:
        None: The project is written to disk under `project_dir`.
    """
    pyproject = project_dir / "pyproject.toml"
    pyproject.write_text(read_linter_section_of_real_pyproject())

    package_dir = project_dir / "crisol"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("")
    (package_dir / "bootstrap.py").write_text("")
    for layer_name in LAYER_PACKAGES:
        (package_dir / layer_name).mkdir()
        (package_dir / layer_name / "__init__.py").write_text("")

    offender = package_dir / layer / "offender.py"
    offender.write_text(import_statement + "\n")


def run_linter_in(project_dir: Path) -> LinterOutcome:
    """
    Run `lint-imports` with `project_dir` as the working directory.

    The linter reads its contracts from the `pyproject.toml` in that
    directory and analyzes the `crisol` package it finds there.

    Args:
        project_dir (Path): A directory holding a `pyproject.toml` with an
            import-linter section and a `crisol` package.

    Returns:
        LinterOutcome: `contracts_hold` is True when the linter exited with
            code 0. `report` is its combined stdout and stderr.
    """
    completed = subprocess.run(
        [str(LINT_IMPORTS_EXECUTABLE)],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    return LinterOutcome(
        contracts_hold=completed.returncode == 0,
        report=completed.stdout + completed.stderr,
    )


def test_real_codebase_satisfies_every_layer_contract() -> None:
    """
    The real crisol source tree breaks none of the architecture contracts.

    Args:
        None.

    Returns:
        None: Passes when `LinterOutcome.contracts_hold` is True for the
            repository root. Fails with the linter report otherwise.
    """
    outcome = run_linter_in(REPO_ROOT)
    assert outcome.contracts_hold, outcome.report


@pytest.mark.parametrize(
    ("layer", "forbidden_import"),
    [
        ("domain", "import httpx"),
        ("domain", "import yaml"),
        ("domain", "import pydantic"),
        ("domain", "import crisol.infrastructure"),
        ("application", "import httpx"),
        ("application", "import crisol.infrastructure"),
        ("application", "import crisol.entrypoints"),
        ("infrastructure", "import crisol.application"),
        ("infrastructure", "import crisol.bootstrap"),
        ("entrypoints", "import crisol.infrastructure"),
        ("domain", "import torch"),
        ("infrastructure", "import transformers"),
        ("application", "import unsloth"),
    ],
)
def test_forbidden_import_breaks_a_contract(
    tmp_path: Path, layer: str, forbidden_import: str
) -> None:
    """
    A module that imports something its layer may not import fails the linter.

    Args:
        tmp_path (Path): Pytest fixture, a fresh empty directory for the
            throwaway project.
        layer (str): Layer package that contains the offending module,
            supplied by the parametrize table.
        forbidden_import (str): The import statement that layer must not
            contain, supplied by the parametrize table.

    Returns:
        None: Passes when `LinterOutcome.contracts_hold` is False for the
            throwaway project, that is, the violation was detected.
    """
    write_project_with_one_import(tmp_path, layer, forbidden_import)
    outcome = run_linter_in(tmp_path)
    assert not outcome.contracts_hold, outcome.report


def test_allowed_import_keeps_every_contract(tmp_path: Path) -> None:
    """
    A permitted import (application -> domain) does not fail the linter.

    This guards the tests above against a broken setup: if the linter failed
    on everything, those tests would pass without proving anything.

    Args:
        tmp_path (Path): Pytest fixture, a fresh empty directory for the
            throwaway project.

    Returns:
        None: Passes when `LinterOutcome.contracts_hold` is True for the
            throwaway project, that is, no contract was broken.
    """
    write_project_with_one_import(
        tmp_path, "application", "import crisol.domain"
    )
    outcome = run_linter_in(tmp_path)
    assert outcome.contracts_hold, outcome.report
