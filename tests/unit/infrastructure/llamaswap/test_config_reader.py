"""Tests for LlamaSwapConfigReader (llama-swap v280 config semantics).

Semantics, from the v280 loader: `globalTTL` (seconds, default 0, not
negative) is the default; a model `ttl` of -1 or none uses it; `ttl: 0`
never unloads; a model ttl below -1 is invalid.

The file is ordered functions, then tests.
"""

from datetime import timedelta
from pathlib import Path

import pytest

from crisol.domain.errors import ModelConfigError
from crisol.domain.models import ConfiguredModel
from crisol.infrastructure.llamaswap.config_reader import LlamaSwapConfigReader


def read(tmp_path: Path, text: str) -> list[ConfiguredModel]:
    """
    Write `text` as the config file and read the models from it.

    :param Path tmp_path: An existing directory.
    :param str text: The YAML content.
    :returns: What the reader returns.
    :rtype: list[ConfiguredModel]
    """
    path = tmp_path / "llama-swap.yaml"
    path.write_text(text)
    return LlamaSwapConfigReader(path).models()


def ttls(models: list[ConfiguredModel]) -> dict[str, timedelta | None]:
    """
    Map each model id to its ttl.

    :param list[ConfiguredModel] models: The models.
    :returns: The ttl by id.
    :rtype: dict[str, timedelta | None]
    """
    return {model.id: model.ttl for model in models}


def test_model_ttl_is_used_when_set(tmp_path: Path) -> None:
    """
    A positive model ttl wins over the global one.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the model ttl is in seconds.
    :rtype: None
    """
    text = "globalTTL: 60\nmodels:\n  a:\n    ttl: 900\n"
    assert ttls(read(tmp_path, text)) == {"a": timedelta(seconds=900)}


def test_missing_model_ttl_inherits_the_global_ttl(tmp_path: Path) -> None:
    """
    A model without ttl uses globalTTL.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the global value is the effective ttl.
    :rtype: None
    """
    text = "globalTTL: 60\nmodels:\n  a:\n    cmd: x\n"
    assert ttls(read(tmp_path, text)) == {"a": timedelta(seconds=60)}


def test_ttl_minus_one_inherits_the_global_ttl(tmp_path: Path) -> None:
    """
    An explicit -1 means "use globalTTL", like no ttl.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the global value is the effective ttl.
    :rtype: None
    """
    text = "globalTTL: 60\nmodels:\n  a:\n    ttl: -1\n"
    assert ttls(read(tmp_path, text)) == {"a": timedelta(seconds=60)}


def test_ttl_zero_never_unloads_even_with_a_global_ttl(
    tmp_path: Path,
) -> None:
    """
    An explicit 0 means never unload, not "use globalTTL".

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the effective ttl is None.
    :rtype: None
    """
    text = "globalTTL: 60\nmodels:\n  a:\n    ttl: 0\n"
    assert ttls(read(tmp_path, text)) == {"a": None}


def test_no_ttl_anywhere_means_never_unloads(tmp_path: Path) -> None:
    """
    The global default is 0 (never), so a model without ttl never unloads.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the effective ttl is None.
    :rtype: None
    """
    assert ttls(read(tmp_path, "models:\n  a:\n    cmd: x\n")) == {"a": None}


def test_models_keep_the_file_order(tmp_path: Path) -> None:
    """
    Models come in the order the file declares them.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the ids are in file order.
    :rtype: None
    """
    models = read(tmp_path, "models:\n  b:\n    ttl: 1\n  a:\n    ttl: 1\n")
    assert [model.id for model in models] == ["b", "a"]


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        pytest.param("globalTTL: -5\nmodels:\n  a: {}\n", "globalTTL", id="g"),
        pytest.param("models:\n  a:\n    ttl: -2\n", "'a'", id="below-minus"),
        pytest.param("models:\n  a:\n    ttl: true\n", "'a'", id="bool"),
        pytest.param("models:\n  a:\n    ttl: '15'\n", "'a'", id="string"),
        pytest.param("models:\n  a:\n    ttl: 1.5\n", "'a'", id="float"),
        pytest.param(
            "globalTTL: true\nmodels:\n  a: {}\n", "globalTTL", id="gbool"
        ),
        pytest.param("models:\n  a: 3\n", "'a'", id="model-not-mapping"),
        pytest.param("models:\n  a:\n", "'a'", id="model-null"),
        pytest.param("models: [a]\n", "models", id="models-list"),
        pytest.param("models: {}\n", "no models", id="models-empty"),
        pytest.param("globalTTL: 5\n", "no models", id="models-missing"),
        pytest.param("- a\n- b\n", "mapping", id="not-mapping"),
        pytest.param("", "no models", id="empty-file"),
        pytest.param("models: [\n", "invalid YAML", id="syntax"),
        pytest.param("models:\n  '':\n    ttl: 1\n", "models", id="blank-id"),
        pytest.param(
            "models:\n  a:\n    ttl: 99999999999999999999\n",
            "'a'",
            id="huge-ttl",
        ),
        pytest.param(
            "globalTTL: 99999999999999999999\nmodels:\n  a: {}\n",
            "'a'",
            id="huge-global-ttl",
        ),
        pytest.param("models:\n  a:\n    ttl: null\n", "'a'", id="ttl-null"),
        pytest.param("[]\n", "mapping", id="empty-list"),
        pytest.param('""\n', "mapping", id="empty-string"),
    ],
)
def test_invalid_files_raise_a_config_error_naming_the_file(
    tmp_path: Path, text: str, needle: str
) -> None:
    """
    Each invalid file raises ModelConfigError naming the file and the cause.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: The YAML content, from the parametrize table.
    :param str needle: Text the message must contain, from the table.
    :returns: Nothing. Passes when the error names the file and the needle.
    :rtype: None
    """
    with pytest.raises(ModelConfigError) as caught:
        read(tmp_path, text)
    assert "llama-swap.yaml" in str(caught.value)
    assert needle in str(caught.value)


def test_a_negative_global_ttl_is_refused_as_negative(
    tmp_path: Path,
) -> None:
    """
    `globalTTL: -1` is refused with the reason, unlike a model `ttl: -1`.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the error says "must not be negative".
    :rtype: None
    """
    with pytest.raises(ModelConfigError, match="must not be negative"):
        read(tmp_path, "globalTTL: -1\nmodels:\n  a: {}\n")


def test_missing_file_names_the_path(tmp_path: Path) -> None:
    """
    A file that does not exist raises ModelConfigError with its path.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the message holds the path.
    :rtype: None
    """
    path = tmp_path / "absent.yaml"
    with pytest.raises(ModelConfigError, match=r"absent\.yaml"):
        LlamaSwapConfigReader(path).models()


def test_a_directory_is_a_config_error_not_an_os_error(
    tmp_path: Path,
) -> None:
    """
    A path that is a directory does not leak an OSError.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ModelConfigError is raised.
    :rtype: None
    """
    with pytest.raises(ModelConfigError):
        LlamaSwapConfigReader(tmp_path).models()


def test_a_binary_file_is_a_config_error_not_a_decode_error(
    tmp_path: Path,
) -> None:
    """
    Bytes that are not UTF-8 do not leak a UnicodeDecodeError.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ModelConfigError names the file.
    :rtype: None
    """
    path = tmp_path / "llama-swap.yaml"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ModelConfigError, match=r"llama-swap\.yaml"):
        LlamaSwapConfigReader(path).models()


def test_building_the_reader_does_not_read_the_file(tmp_path: Path) -> None:
    """
    A missing file only fails when models() is called.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when construction succeeds.
    :rtype: None
    """
    LlamaSwapConfigReader(tmp_path / "later.yaml")


def cmds(models: list[ConfiguredModel]) -> dict[str, str | None]:
    """
    Map each model id to its launch command.

    :param list[ConfiguredModel] models: The models.
    :returns: The cmd by id.
    :rtype: dict[str, str | None]
    """
    return {model.id: model.cmd for model in models}


def test_cmd_is_read_as_written_when_there_is_no_macro(
    tmp_path: Path,
) -> None:
    """
    A cmd without macros is kept, stripped of surrounding whitespace.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the cmd equals the written text.
    :rtype: None
    """
    text = "models:\n  a:\n    cmd: |\n      server --port ${PORT}\n"
    assert cmds(read(tmp_path, text)) == {"a": "server --port ${PORT}"}


def test_missing_cmd_is_none(tmp_path: Path) -> None:
    """
    A model without cmd has no launch command.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when cmd is None.
    :rtype: None
    """
    assert cmds(read(tmp_path, "models:\n  a:\n    ttl: 5\n")) == {"a": None}


def test_macros_are_expanded_in_cmd(tmp_path: Path) -> None:
    """
    `${name}` is replaced by the macro text, and `${PORT}` stays.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the cmd holds the expanded text.
    :rtype: None
    """
    text = (
        "macros:\n"
        '  "base": server --port ${PORT} --threads 6\n'
        "models:\n"
        "  a:\n"
        "    cmd: |\n"
        "      ${base}\n"
        "      --ctx-size 8\n"
    )
    expected = "server --port ${PORT} --threads 6\n--ctx-size 8"
    assert cmds(read(tmp_path, text)) == {"a": expected}


def test_a_macro_may_use_an_earlier_macro(tmp_path: Path) -> None:
    """
    Macros are expanded in file order, so a later one can use an earlier.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when both levels are expanded.
    :rtype: None
    """
    text = (
        "macros:\n"
        "  one: A\n"
        '  two: "${one} B"\n'
        "models:\n"
        "  a:\n"
        "    cmd: ${two} C\n"
    )
    assert cmds(read(tmp_path, text)) == {"a": "A B C"}


def test_a_block_scalar_macro_in_the_middle_of_a_cmd(tmp_path: Path) -> None:
    """
    A multi-line macro is stripped of its trailing newline, so the text
    after it follows on the same line.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the cmd is exactly the expected text.
    :rtype: None
    """
    text = (
        "macros:\n"
        "  m: |\n"
        "    --a 1\n"
        "    --b 2\n"
        "models:\n"
        "  a:\n"
        "    cmd: server ${m} --end\n"
    )
    assert cmds(read(tmp_path, text)) == {"a": "server --a 1\n--b 2 --end"}


def test_a_macro_with_a_number_as_its_key_is_expanded(tmp_path: Path) -> None:
    """
    YAML reads `1:` as an int key; `${1}` still names it.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when `${1}` is replaced.
    :rtype: None
    """
    text = "macros:\n  1: x\nmodels:\n  a:\n    cmd: run ${1}\n"
    assert cmds(read(tmp_path, text)) == {"a": "run x"}


def test_every_use_of_a_macro_is_expanded(tmp_path: Path) -> None:
    """
    The same `${m}` twice in a cmd, and twice inside a later macro, are
    all replaced.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when no placeholder is left.
    :rtype: None
    """
    text = (
        "macros:\n"
        "  m: A\n"
        '  n: "${m}-${m}"\n'
        "models:\n"
        "  a:\n"
        "    cmd: ${m} ${m} ${n}\n"
    )
    assert cmds(read(tmp_path, text)) == {"a": "A A A-A"}


def test_changing_a_macro_changes_the_cmd(tmp_path: Path) -> None:
    """
    The cmd reflects the macro value, so a flag change is visible.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when two macro values give two cmds.
    :rtype: None
    """
    template = "macros:\n  m: {flag}\nmodels:\n  a:\n    cmd: ${{m}}\n"
    first = cmds(read(tmp_path, template.format(flag="--x 1")))
    second = cmds(read(tmp_path, template.format(flag="--x 2")))
    assert first != second


def test_an_unknown_macro_is_left_as_written(tmp_path: Path) -> None:
    """
    A `${name}` that is not a macro stays in the text.

    llama-swap reserves some names, such as PORT, so it is not an error.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the placeholder is unchanged.
    :rtype: None
    """
    text = "models:\n  a:\n    cmd: run ${nope}\n"
    assert cmds(read(tmp_path, text)) == {"a": "run ${nope}"}


@pytest.mark.parametrize(
    "text",
    [
        "macros: [a]\nmodels:\n  a:\n    cmd: x\n",
        "macros:\n  m: 3\nmodels:\n  a:\n    cmd: x\n",
        "models:\n  a:\n    cmd: [x]\n",
        "models:\n  a:\n    cmd: '   '\n",
    ],
)
def test_invalid_macros_or_cmd_raise_a_config_error(
    tmp_path: Path, text: str
) -> None:
    """
    A macro table or cmd of the wrong type is a ModelConfigError.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: The YAML to try, from the parametrize table.
    :returns: Nothing. Passes when ModelConfigError is raised.
    :rtype: None
    """
    with pytest.raises(ModelConfigError):
        read(tmp_path, text)
