"""Tests for the CLI commands over `registry: yaml`.

Provider, runtime and hardware stay fake. The models file maps the alias
`qwen3-1.7b-q8_0` to the fake server's only model, so the commands can run end
to end without a server.

The file is ordered constants, functions, then tests.
"""

import csv
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.entrypoints.cli.main import app

RUNNER = CliRunner()
MODELS = (
    "models:\n"
    "  - {alias: qwen3-1.7b-q8_0, id: fake-model, roles: [chat]}\n"
    "  - {alias: code-moe, id: other-id, roles: [code]}\n"
)
PROMPTS = "cases:\n  - {name: short, prompt: Hi there., max_tokens: 8}\n"


def use_yaml_registry(
    monkeypatch: pytest.MonkeyPatch, models_file: Path
) -> None:
    """
    Select the yaml registry through the environment.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path models_file: The file the registry reads.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_REGISTRY", "yaml")
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(models_file))


@pytest.fixture
def models_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """
    Write a valid models file and select the yaml registry with it.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: The models file.
    :rtype: Path
    """
    path = tmp_path / "models.yaml"
    path.write_text(MODELS)
    use_yaml_registry(monkeypatch, path)
    return path


@pytest.mark.usefixtures("models_file")
def test_doctor_finds_the_default_model_through_the_yaml_registry() -> None:
    """
    The default alias resolves in the file and its id is served.

    :returns: Nothing. Passes when exit is 0 and the check passes.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0
    assert '"Default model configured"' in result.stdout
    assert "'fake-model' is served" in result.stdout.replace("\\u0027", "'")


@pytest.mark.usefixtures("models_file")
def test_doctor_fails_when_the_default_alias_is_not_in_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An alias missing from the file is a FAIL, not a crash.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 1 and the alias is named.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_DEFAULT_MODEL", "nope")
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "nope" in result.stdout


@pytest.mark.usefixtures("models_file")
def test_chat_uses_the_models_file_default_for_chat() -> None:
    """
    The one-shot reply comes from the model the file lists for chat.

    :returns: Nothing. Passes when exit is 0 and a reply is printed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["chat", "hi"])
    assert result.exit_code == 0
    assert result.stdout.strip() != ""


@pytest.mark.usefixtures("models_file")
def test_chat_rejects_an_alias_missing_from_the_file() -> None:
    """
    `--model` with an alias the file does not have is a short error.

    :returns: Nothing. Passes when exit is 1 and stderr names the alias.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["chat", "--model", "ghost", "hi"])
    assert result.exit_code == 1
    assert "ghost" in result.output


@pytest.mark.usefixtures("models_file")
def test_bench_runs_the_alias_resolved_through_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    bench resolves the default alias to the file's id and records it.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the CSV row holds `fake-model`.
    :rtype: None
    """
    prompts = tmp_path / "prompts.yaml"
    prompts.write_text(PROMPTS)
    csv_path = tmp_path / "bench.csv"
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(prompts))
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(csv_path))
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 0
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["model"] for row in rows] == ["fake-model"]


@pytest.mark.parametrize("command", [["doctor"], ["chat", "hi"], ["bench"]])
def test_a_bad_models_file_is_a_short_error_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    """
    A missing models file stops each command with exit 1, no traceback.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] command: The command line, from the parametrize table.
    :returns: Nothing. Passes when exit is 1 and the file name shows.
    :rtype: None
    """
    use_yaml_registry(monkeypatch, tmp_path / "gone.yaml")
    result = RUNNER.invoke(app, command)
    assert result.exit_code == 1
    assert "gone.yaml" in result.output
    assert "Traceback" not in result.output
