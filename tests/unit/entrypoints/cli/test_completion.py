"""Tests for the tab completion of model ids and presets.

The registry is a fake; no file, network or shell is touched.

The file is ordered constants, functions, then tests.
"""

import pytest
from typer.testing import CliRunner

from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError
from crisol.domain.models import ModelRole, ModelSpec, Preset
from crisol.entrypoints.cli import completion as completion_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.registry import InMemoryRegistry

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
SMALL_ID = "qwen3-1.7b-q4_k_m"
PRESETS = (
    Preset("long", (), 32768),
    Preset("fast", (), 4096),
)
SPECS = (
    ModelSpec(
        "qwen", BASE_ID, frozenset({ModelRole.CHAT}), 8192, presets=PRESETS
    ),
    ModelSpec("small", SMALL_ID, frozenset({ModelRole.CHAT}), 4096),
)
COMPLETING_COMMANDS = (
    "chat --model",
    "chat -m",
    "bench --model",
    "model show",
    "model pull",
    "model set",
    "model remove",
    "runtime unload",
    "connect continue --model",
    "connect continue -m",
    "connect copilot --model",
    "connect copilot -m",
)


def use_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Make the completion read the fake registry.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing.
    :rtype: None
    """
    registry = InMemoryRegistry(SPECS)
    monkeypatch.setattr(completion_module, "load_settings", Settings)
    monkeypatch.setattr(
        completion_module, "build_registry", lambda _settings: registry
    )


def test_ids_are_aliases_and_runtime_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without a colon, the candidates are every alias and runtime id.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the four names are offered in registry
        order, each alias just before its runtime id, base ids only.
    :rtype: None
    """
    use_registry(monkeypatch)
    found = completion_module.complete_model("")
    assert found == ["qwen", BASE_ID, "small", SMALL_ID]


def test_an_id_that_is_its_own_alias_is_offered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A model whose alias equals its runtime id is not listed twice.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means one candidate.
    :rtype: None
    """
    same = ModelSpec("solo", "solo", frozenset({ModelRole.CHAT}), 4096)
    registry = InMemoryRegistry([same])
    monkeypatch.setattr(completion_module, "load_settings", Settings)
    monkeypatch.setattr(
        completion_module, "build_registry", lambda _settings: registry
    )
    assert completion_module.complete_model("") == ["solo"]


@pytest.mark.parametrize("typed", ["wen", "mall", "3-8b", "QW", "Qwen"])
def test_matching_is_a_case_sensitive_prefix(
    monkeypatch: pytest.MonkeyPatch, typed: str
) -> None:
    """
    Text inside a name, or in another case, offers nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str typed: Text that is not a prefix of any name as written.
    :returns: None; a pass means no candidate (the case decision: keep it
        case-sensitive, like the ids themselves).
    :rtype: None
    """
    use_registry(monkeypatch)
    assert completion_module.complete_model(typed) == []


def test_ids_are_filtered_by_what_was_typed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Only candidates that start with the typed text are returned.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means `qwen3-8` keeps only the 8B runtime id.
    :rtype: None
    """
    use_registry(monkeypatch)
    assert completion_module.complete_model("qwen3-8") == [BASE_ID]


def test_after_a_colon_the_presets_of_that_model_are_offered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `<id>:` offers `<id>:<preset>` for each preset of that model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means both presets come back with the typed id.
    :rtype: None
    """
    use_registry(monkeypatch)
    found = completion_module.complete_model(f"{BASE_ID}:")
    assert sorted(found) == [f"{BASE_ID}:fast", f"{BASE_ID}:long"]


def test_a_partial_preset_name_is_filtered_and_an_alias_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `<alias>:lo` offers only the presets starting with `lo`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the single `qwen:long` comes back.
    :rtype: None
    """
    use_registry(monkeypatch)
    assert completion_module.complete_model("qwen:lo") == ["qwen:long"]


def test_a_colon_after_an_unknown_id_gives_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A colon after an id that is not registered offers nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means an empty list.
    :rtype: None
    """
    use_registry(monkeypatch)
    assert completion_module.complete_model("nope:") == []


def test_a_colon_after_a_model_without_presets_gives_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A colon after a model that has no presets offers nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means an empty list.
    :rtype: None
    """
    use_registry(monkeypatch)
    assert completion_module.complete_model(f"{SMALL_ID}:") == []


def test_a_broken_registry_gives_an_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A registry that cannot be built never raises out of the callback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means `[]` for a ConfigError.
    :rtype: None
    """

    def broken(_settings: Settings) -> None:
        raise ConfigError("bad models file")

    use_registry(monkeypatch)
    monkeypatch.setattr(completion_module, "build_registry", broken)
    assert completion_module.complete_model("") == []


def test_broken_settings_give_an_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Settings that fail to load with any error never raise either.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means `[]` for a RuntimeError.
    :rtype: None
    """

    def explode() -> Settings:
        raise RuntimeError("boom")

    use_registry(monkeypatch)
    monkeypatch.setattr(completion_module, "load_settings", explode)
    assert completion_module.complete_model("") == []


@pytest.mark.parametrize("command", COMPLETING_COMMANDS)
def test_shell_completion_reaches_the_callback(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """
    TAB after each command's model argument prints the matching ids.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str command: The words typed before the model, as one string.
    :returns: None; a pass means the shell protocol lists only `small`
        for the text `sm`.
    :rtype: None
    """
    use_registry(monkeypatch)
    words = f"crisol {command} sm"
    env = {
        "_CRISOL_COMPLETE": "complete_bash",
        "COMP_WORDS": words,
        "COMP_CWORD": str(len(words.split()) - 1),
    }
    result = RUNNER.invoke(app, [], env=env, prog_name="crisol")
    assert result.output.split() == ["small"]
