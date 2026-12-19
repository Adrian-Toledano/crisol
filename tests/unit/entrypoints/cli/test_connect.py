"""Tests for `crisol connect continue` and `crisol connect copilot`.

They put an in-memory registry in place of `models.yaml`; no server and no
file is involved.

The file is ordered constants, functions, then tests.
"""

import importlib.metadata
import json
import os
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from crisol.application.copilot_instructions import copilot_instructions
from crisol.application.editor_entries import EditorSource, editor_entries
from crisol.config.settings import ConfigError, Settings
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings
from crisol.entrypoints.cli import connect as connect_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration
from crisol.infrastructure.fakes.registry import InMemoryRegistry

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
OTHER_ID = "qwen3-1.7b-q8_0"
BASE_URL = "http://127.0.0.1:8080/v1"
BASE_COMMAND = SharedSettings(base="llama-server --jinja")


def make_spec(runtime_id: str, presets: tuple[Preset, ...]) -> ModelSpec:
    """
    Build a model with a context length.

    :param str runtime_id: Its alias and runtime id.
    :param tuple[Preset, ...] presets: Its presets.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias=runtime_id,
        runtime_id=runtime_id,
        roles=frozenset({ModelRole.CHAT}),
        context_length=8192,
        presets=presets,
    )


def make_source(specs: tuple[ModelSpec, ...] | None = None) -> EditorSource:
    """
    Build the registry and shared settings the command reads.

    :param tuple[ModelSpec, ...] | None specs: The models; by default two,
        the first with a preset.
    :returns: The source.
    :rtype: EditorSource
    """
    if specs is None:
        long = Preset("long", (), 32768, 300)
        specs = (make_spec(BASE_ID, (long,)), make_spec(OTHER_ID, ()))
    return EditorSource(InMemoryRegistry(specs), BASE_COMMAND)


def install(
    monkeypatch: pytest.MonkeyPatch,
    source: EditorSource | None = None,
    base_url: str = BASE_URL,
) -> None:
    """
    Make the command read an in-memory source and given settings.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param EditorSource | None source: What to read; default two models.
    :param str base_url: The `settings.base_url` the command sees.
    :returns: Nothing.
    :rtype: None
    """
    chosen = source or make_source()

    def build(_settings: Settings) -> EditorSource:
        return chosen

    monkeypatch.setattr(connect_module, "build_editor_source", build)

    def load() -> Settings:
        return Settings(registry="yaml", base_url=base_url)

    monkeypatch.setattr(connect_module, "load_settings", load)


def expected_text(
    models: tuple[str, ...] = (), include_presets: bool = False
) -> str:
    """
    Render what the command should print.

    :param tuple[str, ...] models: The `--model` names.
    :param bool include_presets: Whether `--presets` is given.
    :returns: The text.
    :rtype: str
    """
    source = make_source()
    entries = editor_entries(
        source.registry, source.shared, models, include_presets
    )
    return ContinueIntegration().render(
        entries, BASE_URL, connect_module.package_version()
    )


def enter_empty_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Path, Path]:
    """
    Make HOME and the working directory two separate empty directories.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: The home directory and the working directory.
    :rtype: tuple[Path, Path]
    """
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("HOME", str(home))
    return home, work


def listed_ids(output: str) -> list[str]:
    """
    Read the model ids of a printed document.

    :param str output: Standard output of the command.
    :returns: The `model` values, in order.
    :rtype: list[str]
    """
    document = yaml.safe_load(output)
    return [item["model"] for item in document["models"]]


def test_prints_a_yaml_document_with_the_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the output is a Continue config with every base model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means both models are listed and no preset.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert result.exit_code == 0
    assert listed_ids(result.stdout) == [BASE_ID, OTHER_ID]


def test_stdout_is_only_the_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check standard output equals the rendered text, byte for byte.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means nothing else was printed there.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert result.stdout == expected_text()


def test_continue_version_is_the_package_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the printed config version is the installed Crisol version.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means the version is not a made-up literal.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue"])
    document = yaml.safe_load(result.stdout)
    assert document["version"] == importlib.metadata.version("crisol-ai")


def test_package_version_falls_back_when_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check a missing package gives the fallback version.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means the version is 0.0.0.
    :rtype: None
    """

    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    assert connect_module.package_version() == "0.0.0"


@pytest.mark.parametrize("name", [BASE_ID, OTHER_ID])
def test_model_filters_by_name(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """
    Check `--model` keeps only the named model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str name: The alias or runtime id given.
    :returns: Nothing; a pass means only that model is listed.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue", "-m", name])
    assert listed_ids(result.stdout) == [name]


def test_model_can_be_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check two `--model` options keep both models.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means both are listed.
    :rtype: None
    """
    install(monkeypatch)
    args = ["connect", "continue", "--model", OTHER_ID, "--model", BASE_ID]
    result = RUNNER.invoke(app, args)
    assert listed_ids(result.stdout) == [BASE_ID, OTHER_ID]


def test_presets_adds_the_preset_after_its_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check `--presets` lists each preset right after its base.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means the preset sits between the models.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue", "--presets"])
    expected = [BASE_ID, f"{BASE_ID}:long", OTHER_ID]
    assert listed_ids(result.stdout) == expected


def test_model_can_name_a_preset(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check `--model base:preset` selects just that preset.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means only the preset is listed.
    :rtype: None
    """
    install(monkeypatch)
    name = f"{BASE_ID}:long"
    result = RUNNER.invoke(app, ["connect", "continue", "-m", name])
    assert listed_ids(result.stdout) == [name]


def test_unknown_model_exits_1_with_a_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check an unknown name gives a hint on stderr and nothing on stdout.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means exit 1, the hint, an empty stdout.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue", "-m", "nope"])
    assert result.exit_code == 1
    assert "crisol model list" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_empty_registry_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check a registry with no models is an error with a hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means exit 1 and an empty stdout.
    :rtype: None
    """
    install(monkeypatch, make_source(()))
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert result.exit_code == 1
    assert "crisol model add" in result.stderr
    assert result.stdout == ""


def test_missing_context_length_exits_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check a model without a context length is an error with a hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means exit 1 and an empty stdout.
    :rtype: None
    """
    bare = ModelSpec("a", "a", frozenset({ModelRole.CHAT}), None)
    install(monkeypatch, make_source((bare,)))
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert result.exit_code == 1
    assert "--ctx-size" in result.stderr
    assert result.stdout == ""


def test_writes_no_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the command creates nothing in the working directory or home.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the command succeeded, printed text, and
        left both the home and the working directory empty.
    :rtype: None
    """
    home, work = enter_empty_dirs(monkeypatch, tmp_path)
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "continue", "--presets"])
    assert result.exit_code == 0
    assert result.stdout != ""
    assert list(home.iterdir()) == []
    assert list(work.iterdir()) == []


def test_root_help_lists_connect() -> None:
    """
    Check `crisol --help` names the `connect` group.

    :returns: Nothing; a pass means the group and its help are listed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["--help"])
    assert "connect" in result.stdout
    assert "connect other programs" in result.stdout


def test_connect_help_lists_continue() -> None:
    """
    Check `crisol connect --help` names `continue` without reST fields.

    :returns: Nothing; a pass means the command is listed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["connect", "--help"])
    assert "continue" in result.stdout
    assert ":param" not in result.stdout


def copilot_expected(
    models: tuple[str, ...] = (), include_presets: bool = False
) -> str:
    """
    Render what `connect copilot` should print to standard output.

    :param tuple[str, ...] models: The `--model` names.
    :param bool include_presets: Whether `--presets` is given.
    :returns: The JSON text.
    :rtype: str
    """
    source = make_source()
    entries = editor_entries(
        source.registry, source.shared, models, include_presets
    )
    return CopilotIntegration().render(entries, BASE_URL, "")


def copilot_names(output: str) -> list[str]:
    """
    Read the model ids of a printed JSON fragment.

    :param str output: Standard output of the command.
    :returns: The `id` values, in order.
    :rtype: list[str]
    """
    return [item["id"] for item in json.loads(output)[0]["models"]]


def test_copilot_stdout_is_the_rendered_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check standard output is the renderer's JSON, byte for byte.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means it parses and equals the render.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot"])
    assert result.exit_code == 0
    assert isinstance(json.loads(result.stdout), list)
    assert result.stdout == copilot_expected()


def test_copilot_instructions_go_to_stderr_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the paste instructions are on standard error, not output.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means stderr has them and stdout does not.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot"])
    assert copilot_instructions() in result.stderr
    assert copilot_instructions() not in result.stdout


@pytest.mark.parametrize("name", [BASE_ID, OTHER_ID])
def test_copilot_model_filters_by_name(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """
    Check `--model` keeps only the named model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str name: The alias or runtime id given.
    :returns: Nothing; a pass means output equals the filtered render.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot", "-m", name])
    assert result.stdout == copilot_expected((name,))
    assert len(json.loads(result.stdout)) == 1


def test_copilot_model_can_be_repeated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check two `--model` options keep both models.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means both are listed.
    :rtype: None
    """
    install(monkeypatch)
    args = ["connect", "copilot", "--model", OTHER_ID, "--model", BASE_ID]
    result = RUNNER.invoke(app, args)
    assert result.stdout == copilot_expected((OTHER_ID, BASE_ID))


def test_copilot_presets_adds_the_preset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check `--presets` adds the preset entry.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means output equals the render with presets
        and has three items.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot", "--presets"])
    assert result.stdout == copilot_expected((), True)
    assert len(copilot_names(result.stdout)) == 3


def test_copilot_model_can_name_a_preset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check `--model base:preset` selects just that preset.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means output equals the render for it.
    :rtype: None
    """
    install(monkeypatch)
    name = f"{BASE_ID}:long"
    result = RUNNER.invoke(app, ["connect", "copilot", "-m", name])
    assert result.stdout == copilot_expected((name,))
    assert len(json.loads(result.stdout)) == 1


def test_copilot_unknown_model_exits_1_with_a_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check an unknown name gives a hint on stderr and nothing on stdout.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means exit 1, the hint, an empty stdout.
    :rtype: None
    """
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot", "-m", "nope"])
    assert result.exit_code == 1
    assert "crisol model list" in result.stderr
    assert copilot_instructions() not in result.stderr
    assert result.stdout == ""


def test_copilot_empty_registry_exits_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check a registry with no models is an error with a hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means exit 1 and an empty stdout.
    :rtype: None
    """
    install(monkeypatch, make_source(()))
    result = RUNNER.invoke(app, ["connect", "copilot"])
    assert result.exit_code == 1
    assert "crisol model add" in result.stderr
    assert result.stdout == ""


def test_copilot_writes_no_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the command creates nothing in the working directory or home.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the command succeeded, printed text, and
        left both the home and the working directory empty.
    :rtype: None
    """
    home, work = enter_empty_dirs(monkeypatch, tmp_path)
    install(monkeypatch)
    result = RUNNER.invoke(app, ["connect", "copilot", "--presets"])
    assert result.exit_code == 0
    assert result.stdout != ""
    assert list(home.iterdir()) == []
    assert list(work.iterdir()) == []


def test_connect_help_lists_copilot() -> None:
    """
    Check `crisol connect --help` names `copilot` without reST fields.

    :returns: Nothing; a pass means the command is listed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["connect", "--help"])
    assert "copilot" in result.stdout
    assert ":param" not in result.stdout


@pytest.mark.parametrize("command", ["continue", "copilot"])
@pytest.mark.parametrize("suffix", ["", "/", "/v1", "/v1/"])
def test_a_non_default_base_url_is_used_with_one_v1(
    monkeypatch: pytest.MonkeyPatch, command: str, suffix: str
) -> None:
    """
    Check the printed server URL comes from `settings.base_url`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str command: The `connect` subcommand.
    :param str suffix: How the configured URL ends.
    :returns: Nothing; a pass means the custom host appears with exactly
        one `/v1`, and the default host does not appear.
    :rtype: None
    """
    root = "http://studio.lan:9090"
    install(monkeypatch, base_url=f"{root}{suffix}")
    result = RUNNER.invoke(app, ["connect", command])
    assert result.exit_code == 0
    assert f"{root}/v1" in result.stdout
    assert f"{root}/v1/v1" not in result.stdout
    assert f"{root}//" not in result.stdout
    assert "127.0.0.1" not in result.stdout


@pytest.mark.parametrize("command", ["continue", "copilot"])
def test_the_fake_registry_error_names_the_registry_setting(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """
    Check the error with the default fake registry says how to switch.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str command: The `connect` subcommand.
    :returns: Nothing; a pass means exit 1, a hint naming
        `CRISOL_REGISTRY=yaml` and an empty stdout.
    :rtype: None
    """
    monkeypatch.setattr(connect_module, "load_settings", lambda: Settings())
    result = RUNNER.invoke(app, ["connect", command])
    assert result.exit_code == 1
    assert "CRISOL_REGISTRY=yaml" in result.stderr
    assert "config/models.yaml" in result.stderr
    assert result.stdout == ""


def test_the_yaml_registry_error_keeps_the_model_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check an empty yaml registry gets the model hint, not the switch one.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means the `crisol model add` hint shows and
        the registry-switch hint does not.
    :rtype: None
    """
    install(monkeypatch, make_source(()))
    result = RUNNER.invoke(app, ["connect", "continue"])
    assert "crisol model add" in result.stderr
    assert "CRISOL_REGISTRY" not in result.stderr


@pytest.mark.parametrize("command", ["continue", "copilot"])
def test_an_invalid_models_file_exits_1_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """
    Check a `ConfigError` from reading `models.yaml` is a short message.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str command: The `connect` subcommand.
    :returns: Nothing; a pass means exit 1, the message alone on stderr
        (no traceback, no model hint) and an empty stdout.
    :rtype: None
    """
    install(monkeypatch)

    def broken(_settings: Settings) -> EditorSource:
        raise ConfigError("models.yaml: bad key")

    monkeypatch.setattr(connect_module, "build_editor_source", broken)
    result = RUNNER.invoke(app, ["connect", command])
    assert result.exit_code == 1
    assert "models.yaml: bad key" in result.stderr
    assert "Traceback" not in result.stderr
    assert "crisol model" not in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("command", ["continue", "copilot"])
def test_an_unreadable_settings_file_exits_1_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    """
    Check a settings file that cannot be read is a short message.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :param str command: The `connect` subcommand.
    :returns: Nothing; a pass means exit 1, a message on stderr, no
        traceback and an empty stdout.
    :rtype: None
    """
    if os.geteuid() == 0:
        pytest.skip("root can read a file whose mode is 0")
    settings_file = tmp_path / "config.yaml"
    settings_file.write_text("registry: yaml\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(settings_file))
    settings_file.chmod(0)
    try:
        result = RUNNER.invoke(app, ["connect", command])
    finally:
        settings_file.chmod(0o600)
    assert result.exit_code == 1
    assert str(settings_file) in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
