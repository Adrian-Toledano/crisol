"""Tests for the exact text the models.yaml writer gives a pinned source.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.errors import ConfigError
from crisol.domain.model_files import MODELSCOPE, Mirror, ModelSource
from crisol.domain.models import ModelRole, ModelSpec
from crisol.infrastructure.registry.yaml_writer import (
    parse_models_text,
    splice_entry,
)

PATH = Path("config/models.yaml")
START = """\
models:
  - alias: a
    id: a
    file: a.gguf
    roles: [chat]
    context_length: 4096
"""
PIN = "cd" * 32
PINNED_ENTRY = f"""\
  - alias: c
    id: c
    file: c.gguf
    source: {{repo: Org/Repo, file: c.gguf, revision: v1, sha256: "{PIN}", \
mirrors: {{modelscope: {{repo: Other/Repo, revision: master}}}}}}
    roles: [chat]
    context_length: 4096
"""
DIGITS_ENTRY = """\
  - alias: d
    id: d
    file: d.gguf
    roles: [chat]
    context_length: 4096
    source: {repo: Org/Repo, file: d.gguf, sha256: 1111111111111111111111111\
111111111111111111111111111111111111111}
"""


def spec_with(source: ModelSource) -> ModelSpec:
    """
    Build a spec for entry `c` with a source.

    :param ModelSource source: The source.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias="c",
        runtime_id="c",
        roles=frozenset({ModelRole.CHAT}),
        context_length=4096,
        file="c.gguf",
        source=source,
    )


def test_a_pinned_source_is_written_as_one_flow_mapping_in_key_order() -> None:
    """
    The source line keeps the key order repo, file, revision, sha256,
    mirrors, with the pin quoted.

    :returns: None; a pass means the whole entry text equals the pinned
        one.
    :rtype: None
    """
    source = ModelSource(
        "Org/Repo",
        "c.gguf",
        "v1",
        sha256=PIN,
        mirrors=(Mirror(MODELSCOPE, "Other/Repo", "master"),),
    )
    new = splice_entry(START, spec_with(source))
    assert new == START + PINNED_ENTRY


def test_an_unquoted_all_digit_sha256_gets_the_quote_it_message() -> None:
    """
    YAML reads the digits as a number; the error says to quote the pin.

    :returns: None; a pass means the message is the location followed by
        the whole quote-it sentence.
    :rtype: None
    """
    with pytest.raises(ConfigError) as raised:
        parse_models_text(PATH, START + DIGITS_ENTRY)
    expected = (
        f"{PATH}: entry 2: source: sha256 must be quoted text of 64 "
        'lowercase hex characters, e.g. sha256: "abc..."'
    )
    assert str(raised.value) == expected
