"""The import-linter contracts in pyproject.toml are the executable form of ADR-0002."""

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"
LAYERS = ("domain", "application", "infrastructure", "entrypoints", "config")


def run_lint_imports(cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(LINT_IMPORTS)], cwd=cwd, capture_output=True, text=True, check=False)


def linter_config() -> str:
    text = (REPO_ROOT / "pyproject.toml").read_text()
    return text[text.index("[tool.importlinter]") :]


def make_project(root: Path, layer: str, offending_import: str) -> None:
    """A minimal `crisol` package with the real contracts and one offending import."""
    (root / "pyproject.toml").write_text(linter_config())
    package = root / "crisol"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "bootstrap.py").write_text("")
    for name in LAYERS:
        (package / name).mkdir()
        (package / name / "__init__.py").write_text("")
    (package / layer / "offender.py").write_text(offending_import + "\n")


def test_real_codebase_satisfies_every_layer_contract() -> None:
    result = run_lint_imports(REPO_ROOT)

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("layer", "offending_import"),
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
def test_forbidden_import_is_rejected(tmp_path: Path, layer: str, offending_import: str) -> None:
    make_project(tmp_path, layer, offending_import)

    result = run_lint_imports(tmp_path)

    assert result.returncode != 0, result.stdout


def test_allowed_import_is_accepted(tmp_path: Path) -> None:
    make_project(tmp_path, "application", "import crisol.domain")

    result = run_lint_imports(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
