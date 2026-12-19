"""Tests that the shipped `config/models.yaml` can run agent mode.

The file is copied into a scratch directory and parsed the way the
registry parses it, so the repository file is only read.

The file is ordered constants, functions, then tests.
"""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.doctor.check import Status
from crisol.application.doctor.editor_checks import EditorAgentContextCheck
from crisol.application.editor_entries import EditorSource
from crisol.config.settings import Settings
from crisol.entrypoints.cli import connect as connect_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.served_models import FakeServedModels
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

RUNNER = CliRunner()
SHIPPED = Path(__file__).resolve().parents[2] / "config" / "models.yaml"
AGENT_ID = "qwen3-1.7b-q8_0:agent"


def shipped_source(tmp_path: Path) -> EditorSource:
    """
    Parse a copy of the shipped models file.

    :param Path tmp_path: A scratch directory.
    :returns: The registry and shared settings of the copy.
    :rtype: EditorSource
    """
    copy = tmp_path / "models.yaml"
    shutil.copyfile(SHIPPED, copy)
    registry = YamlModelRegistry(copy)
    return EditorSource(registry, registry.shared)


def test_the_doctor_passes_with_the_shipped_models(tmp_path: Path) -> None:
    """
    The shipped 1.7B agent preset makes agent mode possible.

    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means PASS naming the preset and the 8B.
    :rtype: None
    """
    check = EditorAgentContextCheck(
        FakeServedModels([]), shipped_source(tmp_path)
    )
    result = check.run()
    assert result.status is Status.PASS
    assert AGENT_ID in result.message
    assert "qwen3-8b-q4_k_m has 16384 only" in result.message


def test_connect_prints_no_warning_for_the_shipped_models(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With the presets listed, the shipped models need no warning.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means an empty standard error for both editors.
    :rtype: None
    """
    source = shipped_source(tmp_path)
    monkeypatch.setattr(
        connect_module, "build_editor_source", lambda _settings: source
    )
    monkeypatch.setattr(
        connect_module, "load_settings", lambda: Settings(registry="yaml")
    )
    continue_run = RUNNER.invoke(app, ["connect", "continue", "--presets"])
    assert continue_run.exit_code == 0
    assert "warning:" not in continue_run.stderr
    copilot_run = RUNNER.invoke(app, ["connect", "copilot", "--presets"])
    assert copilot_run.exit_code == 0
    assert "warning:" not in copilot_run.stderr
