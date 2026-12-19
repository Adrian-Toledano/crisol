"""Tests for the agent-context warning of `crisol connect`.

The warning is one line on standard error, never on standard output, and
it comes from the same decision the doctor check uses.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.agent_context import AGENT_PRESET_COMMAND
from crisol.application.editor_entries import EditorSource
from crisol.domain.models import Preset
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from tests.unit.entrypoints.cli.test_connect import (
    BASE_COMMAND,
    BASE_ID,
    OTHER_ID,
    expected_text,
    install,
    make_spec,
)

RUNNER = CliRunner()
MARKER = "warning:"
AGENT = Preset("agent", (), 40960)


def agent_source() -> EditorSource:
    """
    Build a registry whose models both have an agent-size preset.

    :returns: The source.
    :rtype: EditorSource
    """
    specs = (make_spec(BASE_ID, (AGENT,)), make_spec(OTHER_ID, (AGENT,)))
    return EditorSource(InMemoryRegistry(specs), BASE_COMMAND)


def test_continue_warns_on_stderr_and_keeps_stdout_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No model reaches the agent window: one warning line on stderr.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means stderr names both models and the preset
        command, stdout is exactly the document, and the exit is 0.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert result.exit_code == 0
    assert result.stdout == expected_text()
    assert MARKER in result.stderr
    assert BASE_ID in result.stderr
    assert OTHER_ID in result.stderr
    assert AGENT_PRESET_COMMAND in result.stderr
    assert MARKER not in result.stdout


def test_copilot_warns_on_stderr_and_keeps_stdout_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The Copilot command warns the same way.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means one warning line on stderr naming the
        models and the command, none on stdout.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot"])
    assert result.exit_code == 0
    assert result.stderr.count(MARKER) == 1
    assert BASE_ID in result.stderr
    assert AGENT_PRESET_COMMAND in result.stderr
    assert MARKER not in result.stdout


def test_continue_is_silent_when_a_preset_reaches_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Agent-size presets are listed with --presets: nothing to warn about.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means no warning on stderr.
    :rtype: None
    """
    install(monkeypatch, agent_source())
    result = RUNNER.invoke(app, ["connect", "continue", "--presets"])
    assert result.exit_code == 0
    assert MARKER not in result.stderr


def test_copilot_is_silent_when_a_preset_reaches_the_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The Copilot command is silent in the same case.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means no warning on stderr.
    :rtype: None
    """
    install(monkeypatch, agent_source())
    result = RUNNER.invoke(app, ["connect", "copilot", "--presets"])
    assert result.exit_code == 0
    assert MARKER not in result.stderr


def test_the_warning_counts_only_what_is_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without --presets the agent presets are not connected, so it warns.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means a warning even though the registry has
        agent-size presets.
    :rtype: None
    """
    install(monkeypatch, agent_source())
    result = RUNNER.invoke(app, ["connect", "copilot"])
    assert MARKER in result.stderr


def test_write_also_warns_on_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --write prints its summary on stdout and the warning on stderr.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means the warning is on stderr only.
    :rtype: None
    """
    install(monkeypatch)
    target = tmp_path / "chatLanguageModels.json"
    args = ["connect", "copilot", "--write", "--path", str(target)]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    assert MARKER in result.stderr
    assert MARKER not in result.stdout


def test_continue_write_warns_on_stderr_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `continue --write` prints its summary on stdout, the warning on stderr.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means the warning names the 40000 window on
        stderr and stdout holds no warning.
    :rtype: None
    """
    install(monkeypatch)
    target = tmp_path / "continue.yaml"
    args = ["connect", "continue", "--write", "--path", str(target)]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    assert "warning: no window of 40000" in result.stderr
    assert MARKER not in result.stdout
    assert result.stdout.strip() != ""


def test_continue_write_is_silent_when_a_preset_reaches_the_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A satisfied registry gives an empty standard error with `--write`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: None. A pass means stderr is empty.
    :rtype: None
    """
    install(monkeypatch, agent_source())
    target = tmp_path / "continue.yaml"
    args = ["connect", "continue", "--write", "--presets"]
    args += ["--path", str(target)]
    result = RUNNER.invoke(app, args)
    assert result.exit_code == 0
    assert result.stderr == ""
