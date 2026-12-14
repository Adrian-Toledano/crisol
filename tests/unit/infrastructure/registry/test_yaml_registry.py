"""Tests for YamlModelRegistry: how it reads and rejects its file.

The port invariants are in `tests/contracts/test_model_registry.py`. Here:
the file format, the errors, and the repository's own `config/models.yaml`.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.config.settings import ConfigError
from crisol.domain.models import ModelRole, ModelSpec
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

REPO_ROOT = Path(__file__).resolve().parents[4]
REPO_MODELS = REPO_ROOT / "config" / "models.yaml"
REPO_LLAMA_SWAP = REPO_ROOT / "deploy" / "runtime" / "llama-swap.yaml"
VALID_ENTRY = "  - {alias: a, id: id-a, roles: [chat]}\n"


def load(tmp_path: Path, text: str) -> YamlModelRegistry:
    """
    Write `text` as the models file and load a registry from it.

    :param Path tmp_path: An existing directory.
    :param str text: The YAML content.
    :returns: The registry.
    :rtype: YamlModelRegistry
    """
    path = tmp_path / "models.yaml"
    path.write_text(text)
    return YamlModelRegistry(path)


def test_specs_are_loaded_in_file_order(tmp_path: Path) -> None:
    """
    Each entry becomes a ModelSpec, in the order written.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when list() equals the expected specs.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - {alias: a, id: id-a, roles: [chat, code], context_length: 8}\n"
        "  - {alias: b, id: id-b, roles: [critic]}\n"
    )
    assert load(tmp_path, text).list() == (
        ModelSpec("a", "id-a", frozenset({ModelRole.CHAT, ModelRole.CODE}), 8),
        ModelSpec("b", "id-b", frozenset({ModelRole.CRITIC}), None),
    )


def test_a_missing_file_is_a_config_error_naming_it(tmp_path: Path) -> None:
    """
    A file that does not exist is reported, not leaked as an OSError.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the path.
    :rtype: None
    """
    path = tmp_path / "absent.yaml"
    with pytest.raises(ConfigError, match=r"absent.yaml"):
        YamlModelRegistry(path)


def test_a_non_utf8_file_is_a_cannot_read_config_error(
    tmp_path: Path,
) -> None:
    """
    Bytes that are not UTF-8 are reported, not leaked as a decode error.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError says "cannot read".
    :rtype: None
    """
    path = tmp_path / "models.yaml"
    path.write_bytes(b"models: \xff\xfe\x00")
    with pytest.raises(ConfigError, match="cannot read"):
        YamlModelRegistry(path)


def test_broken_yaml_is_a_config_error_naming_the_file(
    tmp_path: Path,
) -> None:
    """
    YAML that does not parse is reported with the file name.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the file.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=r"models.yaml.*invalid YAML"):
        load(tmp_path, "models: [unclosed\n")


@pytest.mark.parametrize(
    "text",
    ["", "- a\n", "models: {}\n", "models: []\n", "models: text\n"],
)
def test_models_must_be_a_non_empty_list(tmp_path: Path, text: str) -> None:
    """
    A file without a non-empty `models` list is rejected.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: A file body, supplied by the parametrize table.
    :returns: Nothing. Passes when ConfigError says what is expected.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=r"'models' must be a non-empty"):
        load(tmp_path, text)


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("  - text\n", "must be a mapping"),
        ("  - {id: x, roles: [chat]}\n", "alias must be text"),
        ("  - {alias: a, roles: [chat]}\n", "id must be text"),
        ("  - {alias: a, id: x}\n", "roles must be a list"),
        ("  - {alias: a, id: x, roles: chat}\n", "roles must be a list"),
        ("  - {alias: a, id: x, roles: [boss]}\n", "unknown role 'boss'"),
        ("  - {alias: a, id: x, roles: [1]}\n", "unknown role '1'"),
        ("  - {alias: a, id: x, roles: [[chat]]}\n", "unknown role"),
        ("  - {alias: '  ', id: x, roles: [chat]}\n", "alias must not be"),
        ("  - {alias: a, id: ' ', roles: [chat]}\n", "runtime_id must not"),
        ("  - {alias: a, id: x, roles: []}\n", "roles must not be empty"),
        (
            "  - {alias: a, id: x, roles: [chat], context_length: 0}\n",
            "context_length must be at least 1",
        ),
        (
            "  - {alias: a, id: x, roles: [chat], context_length: big}\n",
            "context_length must be int",
        ),
        (
            "  - {alias: a, id: x, roles: [chat], context_length: true}\n",
            "context_length must be int",
        ),
    ],
)
def test_a_bad_entry_is_a_config_error_naming_file_and_entry(
    tmp_path: Path, entry: str, problem: str
) -> None:
    """
    An invalid entry is reported with the file, its position and the cause.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str entry: One bad list item, supplied by the parametrize table.
    :param str problem: The words the message must contain.
    :returns: Nothing. Passes when ConfigError has file, entry 2 and cause.
    :rtype: None
    """
    text = "models:\n" + VALID_ENTRY + entry
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 2" in message
    assert problem in message


def test_a_duplicate_alias_is_a_config_error(tmp_path: Path) -> None:
    """
    Two entries with the same alias are rejected and the alias is named.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names file, entry and alias.
    :rtype: None
    """
    text = "models:\n" + VALID_ENTRY + VALID_ENTRY
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 2" in message
    assert "duplicate alias 'a'" in message


def test_the_repository_models_file_loads() -> None:
    """
    `config/models.yaml` loads, and the 1.7B is the chat default.

    :returns: Nothing. Passes when both aliases exist with their roles.
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    assert registry.default_for(ModelRole.CHAT).alias == "qwen3-1.7b-q8_0"
    assert registry.get("qwen3-8b-q4_k_m").roles == {ModelRole.CHAT}
    assert registry.default_for(ModelRole.CODE).alias == "code-moe"


def test_the_repository_models_match_the_llama_swap_file() -> None:
    """
    Every id in `config/models.yaml` is a model llama-swap serves, and every
    alias resolves to its own spec.

    :returns: Nothing. Passes when the registry ids equal the served ids.
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    served = {m.id for m in LlamaSwapConfigReader(REPO_LLAMA_SWAP).models()}
    specs = registry.list()
    assert {spec.runtime_id for spec in specs} == served
    for spec in specs:
        assert registry.get(spec.alias) is spec
