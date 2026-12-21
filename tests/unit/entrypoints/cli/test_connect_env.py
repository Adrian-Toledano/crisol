"""Tests for `crisol connect env`.

They put an in-memory registry in place of `models.yaml`; no server and no
file is involved.

The file is ordered constants, functions, then tests.
"""

import pytest
from typer.testing import CliRunner

from crisol.application.connect_env import env_text
from crisol.application.editor_entries import EditorSource
from crisol.config.settings import Settings
from crisol.domain.models import SharedSettings
from crisol.entrypoints.cli import connect as connect_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from tests.unit.entrypoints.cli.test_connect import (
    BASE_ID,
    BASE_URL,
    OTHER_ID,
    install,
)

RUNNER = CliRunner()


def test_prints_the_environment_for_the_default_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The command prints the shell text and nothing else.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means stdout is the text for the settings'
        default model and the base models, and the exit is 0.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "env"])
    assert result.exit_code == 0
    assert result.stdout == env_text(BASE_URL, OTHER_ID, (BASE_ID, OTHER_ID))


def test_presets_flag_lists_the_presets_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--presets` adds the `base:preset` ids to the list.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the preset id is a comment line.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "env", "--presets"])
    assert result.exit_code == 0
    assert f"#   {BASE_ID}:long" in result.stdout.splitlines()


def test_model_option_narrows_the_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--model` keeps only that model in the list.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means only the named id is listed.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "env", "-m", BASE_ID])
    lines = result.stdout.splitlines()
    assert f"#   {BASE_ID}" in lines
    assert f"#   {OTHER_ID}" not in lines


def test_unknown_default_model_exits_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A default model missing from the registry is an error.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit 1, a message on stderr, and nothing
        on stdout.
    :rtype: None
    """
    install(monkeypatch)

    def load() -> Settings:
        return Settings(registry="yaml", default_model="missing")

    monkeypatch.setattr(connect_module, "load_settings", load)
    result = RUNNER.invoke(app, ["connect", "env"])
    assert result.exit_code == 1
    assert "unknown model: missing" in result.stderr
    assert result.stdout == ""


def test_empty_registry_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    An empty registry is an error, as for the other commands.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit 1 and nothing on stdout.
    :rtype: None
    """
    install(monkeypatch, EditorSource(InMemoryRegistry(()), SharedSettings()))
    result = RUNNER.invoke(app, ["connect", "env"])
    assert result.exit_code == 1
    assert result.stdout == ""
