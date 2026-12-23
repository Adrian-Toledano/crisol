"""Tests for YamlModelRegistry: how it reads and rejects its file.

The port invariants are in `tests/contracts/test_model_registry.py`. Here:
the file format, the errors, and the repository's own `config/models.yaml`.

The file is ordered constants, functions, then tests.
"""

import re
from pathlib import Path

import pytest

from crisol.domain.errors import ConfigError, ModelNotFound
from crisol.domain.model_files import MODELSCOPE, Mirror, ModelSource
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    EditorRole,
    ModelCapability,
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.registry.fields import parse_file
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

REPO_ROOT = Path(__file__).resolve().parents[4]
REPO_MODELS = REPO_ROOT / "config" / "models.yaml"
TRAINED_CONTEXT = 40960
REPO_LLAMA_SWAP = REPO_ROOT / "deploy" / "runtime" / "llama-swap.yaml"
VALID_ENTRY = "  - {alias: a, id: id-a, roles: [chat]}\n"
FULL_FILE = """\
shared:
  base: "llama-server --port ${PORT}"
  health_check_timeout: 120
  ttl: 300
models:
  - alias: a
    id: id-a
    roles: [chat]
    context_length: 8192
    ttl: 900
    file: a-q4_k_m.gguf
    source: {repo: Org/A-GGUF, file: A-Q4_K_M.gguf, revision: v1}
    flags: [--flash-attn, "on"]
    presets:
      long:
        context_length: 32768
        ttl: 60
        flags: [--cache-type-k, q8_0]
      plain: {}
  - alias: b
    id: id-b
    roles: [code]
"""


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


def test_a_duplicate_alias_with_another_id_is_a_config_error(
    tmp_path: Path,
) -> None:
    """
    Two entries with the same alias and different ids are rejected.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the alias.
    :rtype: None
    """
    other = "  - {alias: a, id: id-b, roles: [chat]}\n"
    with pytest.raises(ConfigError, match="duplicate alias 'a'"):
        load(tmp_path, "models:\n" + VALID_ENTRY + other)


def test_a_duplicate_runtime_id_is_a_config_error(tmp_path: Path) -> None:
    """
    Two entries with the same id and different aliases are rejected.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names file, entry and id.
    :rtype: None
    """
    other = "  - {alias: b, id: id-a, roles: [chat]}\n"
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, "models:\n" + VALID_ENTRY + other)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 2" in message
    assert "duplicate id 'id-a'" in message


def test_an_entry_id_with_a_preset_part_is_a_config_error(
    tmp_path: Path,
) -> None:
    """
    An entry id must be a plain base id: `m:fast` is rejected.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names file, entry and id.
    :rtype: None
    """
    text = "models:\n  - {alias: a, id: 'm:fast', roles: [chat]}\n"
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 1" in message
    assert "id must be a plain model id" in message


def test_a_preset_id_equal_to_another_alias_is_a_config_error(
    tmp_path: Path,
) -> None:
    """
    A preset's `base:name` may not equal another model's alias.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the clashing id.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - {alias: a, id: id-a, roles: [chat], presets: {fast: {}}}\n"
        "  - {alias: 'id-a:fast', id: id-b, roles: [chat]}\n"
    )
    with pytest.raises(ConfigError, match="'id-a:fast'"):
        load(tmp_path, text)


def test_a_preset_id_equal_to_an_earlier_alias_is_a_config_error(
    tmp_path: Path,
) -> None:
    """
    The clash is found when the preset comes after the alias it equals.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the clashing id.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - {alias: 'id-b:fast', id: id-a, roles: [chat]}\n"
        "  - {alias: b, id: id-b, roles: [chat], presets: {fast: {}}}\n"
    )
    with pytest.raises(ConfigError, match="'id-b:fast'"):
        load(tmp_path, text)


def test_a_source_without_revision_defaults_to_main(tmp_path: Path) -> None:
    """
    A `source` with no `revision` pins `main`.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the revision is `main`.
    :rtype: None
    """
    text = (
        "models:\n  - {alias: a, id: x, roles: [chat], "
        "source: {repo: r/r, file: f.gguf}}\n"
    )
    source = load(tmp_path, text).get("a").source
    assert source is not None
    assert source.revision == "main"


def test_a_source_reads_its_pin_and_its_mirrors(tmp_path: Path) -> None:
    """
    `sha256` and `mirrors` of a `source` are read.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the pin and the mirror are on the source.
    :rtype: None
    """
    text = (
        "models:\n  - {alias: a, id: x, roles: [chat], "
        "source: {repo: o/r, file: f.gguf, sha256: " + "ab" * 32 + ", "
        "mirrors: {modelscope: {repo: o/m, revision: abc1}}}}\n"
    )
    source = load(tmp_path, text).get("a").source
    assert source is not None
    assert source.sha256 == "ab" * 32
    assert source.mirrors == (Mirror(MODELSCOPE, "o/m", "abc1"),)


def test_a_mirror_without_a_revision_follows_the_providers_branch(
    tmp_path: Path,
) -> None:
    """
    A mirror may give only the repo: the revision is the provider's branch.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the revision is `master`.
    :rtype: None
    """
    text = (
        "models:\n  - {alias: a, id: x, roles: [chat], "
        "source: {repo: o/r, file: f.gguf, "
        "mirrors: {modelscope: {repo: o/m}}}}\n"
    )
    source = load(tmp_path, text).get("a").source
    assert source is not None
    assert source.mirrors == (Mirror(MODELSCOPE, "o/m", "master"),)


def test_a_preset_with_an_empty_body_is_valid(tmp_path: Path) -> None:
    """
    A preset written as `fast:` (no body) is an empty preset.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the preset has no overrides.
    :rtype: None
    """
    text = "models:\n  - {alias: a, id: x, roles: [chat], presets: {fast: }}\n"
    presets = load(tmp_path, text).get("a").presets
    assert presets == (Preset("fast", (), None, None),)


def test_flags_that_only_start_like_owned_flags_are_accepted(
    tmp_path: Path,
) -> None:
    """
    `-ctk`, `-mg` and a value that merely contains `-c` are not owned.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the flags load unchanged.
    :rtype: None
    """
    text = (
        "models:\n  - {alias: a, id: x, roles: [chat], "
        "flags: ['-ctk q8_0 -mg 1', '--x a-c5']}\n"
    )
    flags = load(tmp_path, text).get("a").flags
    assert flags == ("-ctk q8_0 -mg 1", "--x a-c5")


@pytest.mark.parametrize(
    "name",
    [
        "-a.gguf",
        "a b.gguf",
        "a\nb.gguf",
        "a'b.gguf",
        'a"b.gguf',
        "/a.gguf",
        "../a.gguf",
        "a/../b.gguf",
        "a/./b.gguf",
        "a//b.gguf",
        "a/",
        "",
        "..",
    ],
)
def test_parse_file_rejects_unsafe_names(name: str) -> None:
    """
    A file name that could add flags or leave the models dir is rejected.

    :param str name: An unsafe name, from the table.
    :returns: Nothing. Passes when ConfigError is raised.
    :rtype: None
    """
    with pytest.raises(ConfigError, match="file must be a name"):
        parse_file("where", name)


@pytest.mark.parametrize(
    "name",
    ["a.gguf", "moe-30b-a3b-Q4_K_M.gguf", "sub/dir/a-b_c.1.gguf"],
)
def test_parse_file_accepts_plain_relative_names(name: str) -> None:
    """
    Plain relative names pass unchanged.

    :param str name: A good name, from the table.
    :returns: Nothing. Passes when the name comes back as given.
    :rtype: None
    """
    assert parse_file("where", name) == name


def test_the_repository_models_file_loads() -> None:
    """
    `config/models.yaml` loads, and the 1.7B is the chat default.

    The MoE placeholder is gone from the live registry.

    :returns: Nothing. Passes when both aliases exist with their roles and
        they are the only models.
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    assert registry.default_for(ModelRole.CHAT).alias == "qwen3-1.7b-q8_0"
    assert registry.get("qwen3-8b-q4_k_m").roles == {ModelRole.CHAT}
    assert [spec.alias for spec in registry.list()] == [
        "qwen3-1.7b-q8_0",
        "qwen3-8b-q4_k_m",
    ]


def test_the_repository_models_match_the_llama_swap_file() -> None:
    """
    Every id in `config/models.yaml` (presets included) is a model
    llama-swap serves, and every alias resolves to its own spec.

    :returns: Nothing. Passes when the registry ids equal the served ids.
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    served = {m.id for m in LlamaSwapConfigReader(REPO_LLAMA_SWAP).models()}
    specs = registry.list()
    expected = {spec.runtime_id for spec in specs} | {
        f"{spec.runtime_id}:{preset.name}"
        for spec in specs
        for preset in spec.presets
    }
    assert expected == served
    for spec in specs:
        assert registry.get(spec.alias) is spec


def test_a_full_entry_loads_file_source_flags_and_presets(
    tmp_path: Path,
) -> None:
    """
    The optional fields of an entry become ModelSpec fields, and the
    listing holds base models only, with their presets attached.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when list() equals the expected specs.
    :rtype: None
    """
    registry = load(tmp_path, FULL_FILE)
    assert registry.list() == (
        ModelSpec(
            "a",
            "id-a",
            frozenset({ModelRole.CHAT}),
            8192,
            ttl=900,
            file="a-q4_k_m.gguf",
            source=ModelSource("Org/A-GGUF", "A-Q4_K_M.gguf", "v1"),
            flags=("--flash-attn", "on"),
            presets=(
                Preset("long", ("--cache-type-k", "q8_0"), 32768, ttl=60),
                Preset("plain", (), None),
            ),
        ),
        ModelSpec("b", "id-b", frozenset({ModelRole.CODE}), None),
    )


def test_the_shared_block_is_exposed_and_optional(tmp_path: Path) -> None:
    """
    `shared` becomes SharedSettings; without it every value is None.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when both registries report their settings.
    :rtype: None
    """
    assert load(tmp_path, FULL_FILE).shared == SharedSettings(
        base="llama-server --port ${PORT}",
        health_check_timeout=120,
        ttl=300,
    )
    plain = load(tmp_path, "models:\n" + VALID_ENTRY)
    assert plain.shared == SharedSettings()


def test_resolve_returns_the_base_or_the_merged_preset(
    tmp_path: Path,
) -> None:
    """
    `resolve` of a bare id gives the base spec; of `base:preset` the
    effective spec with the preset merged in. Ids are runtime ids.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when both resolve as expected.
    :rtype: None
    """
    registry = load(tmp_path, FULL_FILE)
    assert registry.resolve(ModelId.parse("id-a")) is registry.get("a")
    merged = registry.resolve(ModelId.parse("id-a:long"))
    assert merged.runtime_id == "id-a:long"
    assert merged.context_length == 32768
    assert merged.flags == (
        "--flash-attn",
        "on",
        "--cache-type-k",
        "q8_0",
    )


@pytest.mark.parametrize("text", ["id-zzz", "id-a:nope", "id-b:long"])
def test_resolve_of_an_unknown_id_raises_model_not_found(
    tmp_path: Path, text: str
) -> None:
    """
    An unknown base or preset is ModelNotFound naming the whole id.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: An id text, supplied by the parametrize table.
    :returns: Nothing. Passes when ModelNotFound names the id.
    :rtype: None
    """
    registry = load(tmp_path, FULL_FILE)
    with pytest.raises(ModelNotFound) as raised:
        registry.resolve(ModelId.parse(text))
    assert raised.value.model == text
    assert text in str(raised.value)


def test_get_does_not_find_a_preset(tmp_path: Path) -> None:
    """
    `get` is by base alias only; presets are reached through `resolve`.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when `a:long` is not found.
    :rtype: None
    """
    with pytest.raises(ModelNotFound):
        load(tmp_path, FULL_FILE).get("a:long")


@pytest.mark.parametrize(
    ("text", "where", "problem"),
    [
        ("models:\n" + VALID_ENTRY + "extra: 1\n", "", "unknown key 'extra'"),
        (
            "shared: {ttl: 1, colour: red}\nmodels:\n" + VALID_ENTRY,
            "shared: ",
            "unknown key 'colour'",
        ),
        (
            "models:\n  - {alias: a, id: x, roles: [chat], gpu: 1}\n",
            "entry 1: ",
            "unknown key 'gpu'",
        ),
        (
            "models:\n  - {alias: a, id: x, roles: [chat], "
            "source: {repo: r, file: f, branch: x}}\n",
            "entry 1: source: ",
            "unknown key 'branch'",
        ),
        (
            "models:\n  - {alias: a, id: x, roles: [chat], "
            "presets: {p: {ttl: 1, gpu: 1}}}\n",
            "entry 1: preset 'p': ",
            "unknown key 'gpu'",
        ),
    ],
)
def test_an_unknown_key_is_a_config_error_naming_file_and_key(
    tmp_path: Path, text: str, where: str, problem: str
) -> None:
    """
    A misspelled or unsupported key anywhere is rejected, never ignored.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: A file body, supplied by the parametrize table.
    :param str where: The place the message must name.
    :param str problem: The words the message must contain.
    :returns: Nothing. Passes when ConfigError has file, place and key.
    :rtype: None
    """
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert where in message
    assert problem in message


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ("file: /abs/a.gguf", "file must be a name under the models dir"),
        ("file: ../a.gguf", "file must be a name under the models dir"),
        ("file: 3", "file must be text"),
        ("source: text", "source must be a mapping"),
        ("source: {repo: r}", "source: file must be text"),
        ("source: {repo: ' ', file: f}", "source: repo must not be blank"),
        ("flags: --x", "flags must be a list of text"),
        ("flags: [1]", "flags must be a list of text"),
        ("flags: [' ']", "flags must not hold a blank item"),
        ("flags: [a, 3]", "flags must be a list of text"),
        ("flags: [--ctx-size, '1']", "use context_length"),
        ("flags: [-c, '1']", "use context_length"),
        ("flags: ['--ctx-size 999']", "use context_length"),
        ("flags: ['--ctx-size=999']", "use context_length"),
        ("flags: ['-c 5']", "use context_length"),
        ("flags: ['-c=5']", "use context_length"),
        ("flags: ['--x 1 -c 5']", "use context_length"),
        ("flags: ['--x 1 --ctx-size=5']", "use context_length"),
        ("flags: ['-c5']", "use context_length"),
        ("flags: ['--x -c5']", "use context_length"),
        ("flags: ['--x 1 --model m.gguf']", "use file, not --model"),
        ("flags: ['--x 1 -m=m.gguf']", "use file, not --model"),
        ("flags: ['-m5']", "use file, not --model"),
        ("flags: ['-m./a.gguf']", "use file, not --model"),
        ("flags: ['--model x.gguf']", "use file, not --model"),
        ("flags: ['--model=x.gguf']", "use file, not --model"),
        ("flags: ['-m x.gguf']", "use file, not --model"),
        ("flags: ['-m=x.gguf']", "use file, not --model"),
        ("flags: ['--x \"unclosed']", "flags: cannot split"),
        ("source: {repo: r, file: f, revision: 123}", "revision must be text"),
        ("source: {repo: o/r, file: f, revision: ''}", "revision must not"),
        ("source: {repo: o/r, file: f, revision: null}", "revision must be"),
        ("source: {file: f}", "source: repo must be text"),
        ("source: {repo: 3, file: f}", "source: repo must be text"),
        ("source: {repo: r, file: f}", "repo must be owner/name"),
        ("source: {repo: o/r, file: f, sha256: 12}", "sha256 must be quoted"),
        ("source: {repo: o/r, file: f, sha256: 1.5}", "sha256 must be quoted"),
        ("source: {repo: o/r, file: f, sha256: [a]}", "sha256 must be quoted"),
        ("source: {repo: o/r, file: f, sha256: abc}", "sha256 must be 64"),
        ("source: {repo: o/r, file: f, mirrors: []}", "mirrors must be a"),
        (
            "source: {repo: o/r, file: f, mirrors: {nowhere: {repo: a/b}}}",
            "unknown provider",
        ),
        (
            "source: {repo: o/r, file: f, mirrors: {modelscope: x}}",
            "mirrors.modelscope must be a mapping",
        ),
        (
            "source: {repo: o/r, file: f, mirrors: {modelscope: {}}}",
            "mirrors.modelscope: repo must be text",
        ),
        (
            "source: {repo: o/r, file: f, mirrors: {modelscope: "
            "{repo: a/b, file: f}}}",
            "unknown key 'file'",
        ),
        ("flags: [' ', --x]", "flags must not hold a blank item"),
        ("flags: [--x, ' ']", "flags must not hold a blank item"),
        ("presets: {p: []}", "preset 'p': must be a mapping"),
        ("presets: {p: ''}", "preset 'p': must be a mapping"),
        ("presets: {p: 0}", "preset 'p': must be a mapping"),
        ("presets: {'a:b': {}}", "preset 'a:b': name"),
        ("presets: {1: {}}", "preset '1': name must be text"),
        (
            "presets: {p: {flags: ['-c=5']}}",
            "preset 'p': flags: use context_length",
        ),
        ("ttl: soon", "ttl must be int"),
        ("ttl: 0", "ttl must be at least 1"),
        ("presets: {p: {ttl: x}}", "preset 'p': ttl must be int"),
        ("presets: {p: {ttl: 0}}", "preset 'p': ttl must be at least 1"),
        ("presets: [a]", "presets must be a mapping"),
        ("presets: {'a b': {}}", "preset 'a b': name"),
        ("presets: {p: 3}", "preset 'p': must be a mapping"),
        ("presets: {p: {flags: x}}", "preset 'p': flags must be a list"),
        (
            "presets: {p: {flags: [--ctx-size, '1']}}",
            "preset 'p': flags: use context_length",
        ),
        (
            "presets: {p: {context_length: 0}}",
            "preset 'p': context_length must be at least 1",
        ),
    ],
)
def test_a_bad_optional_field_is_a_config_error(
    tmp_path: Path, fields: str, problem: str
) -> None:
    """
    Invalid file, source, flags or presets are reported with file, entry
    and cause.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str fields: Extra YAML fields of the entry, from the table.
    :param str problem: The words the message must contain.
    :returns: Nothing. Passes when ConfigError has file, entry and cause.
    :rtype: None
    """
    text = f"models:\n  - {{alias: a, id: x, roles: [chat], {fields}}}\n"
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 1" in message
    assert problem in message


@pytest.mark.parametrize(
    ("shared", "problem"),
    [
        ("text", "shared must be a mapping"),
        ("{ttl: 0}", "ttl must be at least 1"),
        ("{ttl: soon}", "ttl must be int"),
        ("{health_check_timeout: true}", "health_check_timeout must be int"),
        ("{base: 3}", "base must be text"),
    ],
)
def test_a_bad_shared_block_is_a_config_error(
    tmp_path: Path, shared: str, problem: str
) -> None:
    """
    An invalid `shared` block is reported with the file and the cause.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str shared: The value of `shared`, from the table.
    :param str problem: The words the message must contain.
    :returns: Nothing. Passes when ConfigError has file and cause.
    :rtype: None
    """
    text = f"shared: {shared}\nmodels:\n" + VALID_ENTRY
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    assert "models.yaml" in str(raised.value)
    assert problem in str(raised.value)


def test_the_moe_example_loads_with_n_cpu_moe() -> None:
    """
    `docs/examples/models-moe.yaml` is a valid models file with an MoE entry.

    :returns: Nothing. Passes when it loads and its one model passes
        `--n-cpu-moe <int>`.
    :rtype: None
    """
    example = REPO_ROOT / "docs" / "examples" / "models-moe.yaml"
    (spec,) = YamlModelRegistry(example).list()
    assert any(re.fullmatch(r"--n-cpu-moe \d+", f) for f in spec.flags)
    assert spec.source is not None


def test_the_repository_file_keeps_the_8gb_context_limits() -> None:
    """
    The base models keep 16384 tokens (the 8 GB limit), the 1.7B has an
    `agent` preset at 40960 for VS Code agent mode, and the shared timeout
    and ttl are those of the runtime file.

    :returns: Nothing. Passes when the registry serves
        `qwen3-1.7b-q8_0:agent` at 40960, both bases stay at 16384 and the
        8B has no preset (it cannot fit that window on 8 GB).
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    small = registry.get("qwen3-1.7b-q8_0")
    big = registry.get("qwen3-8b-q4_k_m")
    agent = registry.resolve(ModelId.parse("qwen3-1.7b-q8_0:agent"))
    assert agent.context_length == 40960
    assert small.context_length == 16384
    assert big.context_length == 16384
    assert big.presets == ()
    assert registry.shared.health_check_timeout == 300
    assert registry.shared.ttl == 900


def test_no_1_7b_window_exceeds_the_trained_context() -> None:
    """
    llama-server caps `--ctx-size` at the trained context of the model,
    so a larger value in the shipped file is a window that is never served.

    :returns: Nothing. Passes when the 1.7B and each of its presets stay at
        or below TRAINED_CONTEXT.
    :rtype: None
    """
    registry = YamlModelRegistry(REPO_MODELS)
    small = registry.get("qwen3-1.7b-q8_0")
    agent = registry.resolve(ModelId.parse("qwen3-1.7b-q8_0:agent"))
    assert small.context_length is not None
    assert agent.context_length is not None
    assert small.context_length <= TRAINED_CONTEXT
    assert agent.context_length <= TRAINED_CONTEXT


def test_editor_roles_and_capabilities_are_read(tmp_path: Path) -> None:
    """
    The two optional keys become ModelSpec fields, in file order, and a
    preset resolves with the same values as its base.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the spec and the preset carry them.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - alias: a\n"
        "    id: id-a\n"
        "    roles: [chat]\n"
        "    editor_roles: [edit, chat]\n"
        "    capabilities: [tool_use]\n"
        "    presets: {long: {context_length: 99}}\n"
    )
    registry = load(tmp_path, text)
    expected = (EditorRole.EDIT, EditorRole.CHAT)
    assert registry.get("a").editor_roles == expected
    assert registry.get("a").capabilities == (ModelCapability.TOOL_USE,)
    preset = registry.resolve(ModelId.parse("id-a:long"))
    assert preset.editor_roles == expected
    assert preset.capabilities == (ModelCapability.TOOL_USE,)


def test_the_editor_keys_are_optional_with_domain_defaults(
    tmp_path: Path,
) -> None:
    """
    An entry without the keys keeps the ModelSpec defaults.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the defaults are chat, edit, apply and
        no capability
        key (None).
    :rtype: None
    """
    spec = load(tmp_path, "models:\n" + VALID_ENTRY).get("a")
    assert spec.editor_roles == (
        EditorRole.CHAT,
        EditorRole.EDIT,
        EditorRole.APPLY,
    )
    assert spec.capabilities is None


def test_empty_capabilities_list_is_an_explicit_opt_out(
    tmp_path: Path,
) -> None:
    """
    `capabilities: []` is read as an empty tuple, not as absent.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the value is () and not None.
    :rtype: None
    """
    entry = "  - {alias: a, id: x, roles: [chat], capabilities: []}\n"
    spec = load(tmp_path, "models:\n" + entry).get("a")
    assert spec.capabilities == ()


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ("editor_roles: [boss]", "unknown editor role 'boss'"),
        ("editor_roles: [1]", "unknown editor role '1'"),
        ("editor_roles: chat", "editor_roles must be a list"),
        ("editor_roles: {chat: 1}", "editor_roles must be a list"),
        ("editor_roles: []", "editor_roles must not be empty"),
        ("editor_roles: [chat, chat]", "editor_roles must not repeat"),
        ("capabilities: [flying]", "unknown capability 'flying'"),
        ("capabilities: tool_use", "capabilities must be a list"),
        (
            "capabilities: [tool_use, tool_use]",
            "capabilities must not repeat",
        ),
        ("editor_role: [chat]", "unknown key 'editor_role'"),
    ],
)
def test_bad_editor_fields_are_config_errors_naming_the_entry(
    tmp_path: Path, fields: str, problem: str
) -> None:
    """
    Unknown values, empty or repeated lists and non-lists are rejected with
    the file, the entry and the cause.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str fields: The bad key and value, from the parametrize table.
    :param str problem: The words the message must contain.
    :returns: Nothing. Passes when ConfigError names file, entry and cause.
    :rtype: None
    """
    entry = f"  - {{alias: a, id: x, roles: [chat], {fields}}}\n"
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, "models:\n" + entry)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 1" in message
    assert problem in message


def test_an_alias_named_auto_is_a_config_error(tmp_path: Path) -> None:
    """
    `--model auto` means the router, so no model may take that alias.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names file, entry and alias.
    :rtype: None
    """
    text = "models:\n  - {alias: auto, id: id-a, roles: [chat]}\n"
    with pytest.raises(ConfigError) as raised:
        load(tmp_path, text)
    message = str(raised.value)
    assert "models.yaml" in message
    assert "entry 1" in message
    assert "'auto'" in message
