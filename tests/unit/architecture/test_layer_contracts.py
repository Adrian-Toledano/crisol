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
    """

    contracts_hold: bool
    report: str


def read_linter_section_of_real_pyproject() -> str:
    """
    Return the text of `pyproject.toml` from `[tool.importlinter]` to the end.

    The section must stay last in the file, so everything after the header
    belongs to it.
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
    """
    write_project_with_one_import(tmp_path, layer, forbidden_import)
    outcome = run_linter_in(tmp_path)
    assert not outcome.contracts_hold, outcome.report


def test_allowed_import_keeps_every_contract(tmp_path: Path) -> None:
    """
    A permitted import (application -> domain) does not fail the linter.

    This guards the tests above against a broken setup: if the linter failed
    on everything, those tests would pass without proving anything.
    """
    write_project_with_one_import(
        tmp_path, "application", "import crisol.domain"
    )
    outcome = run_linter_in(tmp_path)
    assert outcome.contracts_hold, outcome.report
