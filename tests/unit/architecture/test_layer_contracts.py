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

    :ivar bool contracts_hold: True when the linter exited with code 0, that
        is, every contract was kept.
    :ivar str report: Everything the linter printed (stdout then stderr),
        kept so a failing assertion can show why.
    """

    contracts_hold: bool
    report: str


def write_project_with_one_import(
    project_dir: Path, layer: str, import_statement: str
) -> None:
    """
    Create a minimal `crisol` project in `project_dir` containing one import.

    The project has the same layer packages as the real one and the real
    contracts. A module named `offender.py` is added to `layer` with
    `import_statement` as its only content.

    :param Path project_dir: An existing, empty directory to build the
        project in, normally pytest's `tmp_path`.
    :param str layer: The layer package that receives the offending module.
        One of `LAYER_PACKAGES`, for example "domain".
    :param str import_statement: One line of Python, for example
        "import httpx". It is written to the module as is.
    :returns: Nothing. The project is written to disk under `project_dir`.
    :rtype: None
    """
    pyproject = project_dir / "pyproject.toml"
    pyproject.write_text(read_linter_section_of_real_pyproject())

    package_dir = project_dir / "crisol"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("")
    (package_dir / "bootstrap").mkdir()
    (package_dir / "bootstrap" / "__init__.py").write_text("")
    for layer_name in LAYER_PACKAGES:
        (package_dir / layer_name).mkdir()
        (package_dir / layer_name / "__init__.py").write_text("")

    offender = package_dir / layer / "offender.py"
    offender.write_text(import_statement + "\n")


def write_extra_modules(project_dir: Path, modules: dict[str, str]) -> None:
    """
    Add modules to a project made by `write_project_with_one_import`.

    :param Path project_dir: The throwaway project directory.
    :param dict[str, str] modules: Maps a path relative to the `crisol`
        package (for example "infrastructure/adapter.py") to its source.
        Parent directories are created with an empty `__init__.py`.
    :returns: Nothing. The files are written under `project_dir`.
    :rtype: None
    """
    package_dir = project_dir / "crisol"
    for relative_path, source in modules.items():
        target = package_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        init_file = target.parent / "__init__.py"
        if not init_file.exists():
            init_file.write_text("")
        target.write_text(source)


def read_linter_section_of_real_pyproject() -> str:
    """
    Return the text of `pyproject.toml` from `[tool.importlinter]` to the end.

    The section must stay last in the file, so everything after the header
    belongs to it.

    :returns: The text of the repository's `pyproject.toml`, starting at the
        `[tool.importlinter]` header and running to the end of the file.
    :rtype: str
    :raises ValueError: If the header is not found in `pyproject.toml`.
    """
    text = (REPO_ROOT / "pyproject.toml").read_text()
    section_start = text.index(LINTER_SECTION_HEADER)
    return text[section_start:]


def run_linter_in(project_dir: Path) -> LinterOutcome:
    """
    Run `lint-imports` with `project_dir` as the working directory.

    The linter reads its contracts from the `pyproject.toml` in that
    directory and analyzes the `crisol` package it finds there.

    :param Path project_dir: A directory holding a `pyproject.toml` with an
        import-linter section and a `crisol` package.
    :returns: `contracts_hold` is True when the linter exited with code 0.
        `report` is its combined stdout and stderr.
    :rtype: LinterOutcome
    """
    completed = subprocess.run(
        [str(LINT_IMPORTS_EXECUTABLE)],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return LinterOutcome(
        contracts_hold=completed.returncode == 0,
        report=completed.stdout + completed.stderr,
    )


def test_real_codebase_satisfies_every_layer_contract() -> None:
    """
    The real crisol source tree breaks none of the architecture contracts.

    :returns: Nothing. Passes when `LinterOutcome.contracts_hold` is True for
        the repository root, fails with the linter report otherwise.
    :rtype: None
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
        ("infrastructure", "import huggingface_hub"),
        ("application", "import huggingface_hub"),
    ],
)
def test_forbidden_import_breaks_a_contract(
    tmp_path: Path, layer: str, forbidden_import: str
) -> None:
    """
    A module that imports something its layer may not import fails the linter.

    :param Path tmp_path: Pytest fixture, a fresh empty directory for the
        throwaway project.
    :param str layer: Layer package that contains the offending module,
        supplied by the parametrize table.
    :param str forbidden_import: The import statement that layer must not
        contain, supplied by the parametrize table.
    :returns: Nothing. Passes when `LinterOutcome.contracts_hold` is False for
        the throwaway project, that is, the violation was detected.
    :rtype: None
    """
    write_project_with_one_import(tmp_path, layer, forbidden_import)
    outcome = run_linter_in(tmp_path)
    assert not outcome.contracts_hold, outcome.report


def test_allowed_import_keeps_every_contract(tmp_path: Path) -> None:
    """
    A permitted import (application -> domain) does not fail the linter.

    This guards the tests above against a broken setup: if the linter failed
    on everything, those tests would pass without proving anything.

    :param Path tmp_path: Pytest fixture, a fresh empty directory for the
        throwaway project.
    :returns: Nothing. Passes when `LinterOutcome.contracts_hold` is True for
        the throwaway project, that is, no contract was broken.
    :rtype: None
    """
    write_project_with_one_import(
        tmp_path, "application", "import crisol.domain"
    )
    outcome = run_linter_in(tmp_path)
    assert outcome.contracts_hold, outcome.report


ENTRYPOINT_VIA_BOOTSTRAP = {
    "infrastructure/adapter.py": "",
    "bootstrap/__init__.py": "import crisol.bootstrap.wiring\n",
    "bootstrap/wiring.py": "import crisol.infrastructure.adapter\n",
}
ENTRYPOINT_VIA_CONFIG = {
    "infrastructure/adapter.py": "",
    "config/loader.py": "import crisol.infrastructure.adapter\n",
}


def test_entrypoint_reaches_infrastructure_only_through_bootstrap(
    tmp_path: Path,
) -> None:
    """
    An entrypoint may import bootstrap, which wires infrastructure.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the linter keeps every contract for the
        path entrypoints -> bootstrap -> infrastructure.
    :rtype: None
    """
    write_project_with_one_import(
        tmp_path, "entrypoints", "import crisol.bootstrap"
    )
    write_extra_modules(tmp_path, ENTRYPOINT_VIA_BOOTSTRAP)
    outcome = run_linter_in(tmp_path)
    assert outcome.contracts_hold, outcome.report


@pytest.mark.parametrize(
    ("offender_import", "extra_modules"),
    [
        (
            "import crisol.infrastructure.adapter",
            {"infrastructure/adapter.py": ""},
        ),
        ("import crisol.config.loader", ENTRYPOINT_VIA_CONFIG),
    ],
)
def test_entrypoint_path_to_infrastructure_outside_bootstrap_breaks(
    tmp_path: Path, offender_import: str, extra_modules: dict[str, str]
) -> None:
    """
    Direct or indirect entrypoint -> infrastructure imports still fail.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param str offender_import: Import placed in the entrypoint module.
    :param dict[str, str] extra_modules: Extra modules forming the path.
    :returns: Nothing. Passes when the linter reports a broken contract.
    :rtype: None
    """
    write_project_with_one_import(tmp_path, "entrypoints", offender_import)
    write_extra_modules(tmp_path, extra_modules)
    outcome = run_linter_in(tmp_path)
    assert not outcome.contracts_hold, outcome.report


def test_the_hub_adapter_may_import_huggingface_hub(tmp_path: Path) -> None:
    """
    Only `infrastructure/modelstore/hub_store.py` may import the hub library.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the linter keeps every contract for that
        module importing `huggingface_hub`.
    :rtype: None
    """
    write_project_with_one_import(
        tmp_path, "application", "import crisol.domain"
    )
    write_extra_modules(
        tmp_path,
        {"infrastructure/modelstore/hub_store.py": "import huggingface_hub\n"},
    )
    outcome = run_linter_in(tmp_path)
    assert outcome.contracts_hold, outcome.report
