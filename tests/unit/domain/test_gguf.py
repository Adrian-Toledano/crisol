"""Tests for the GgufHeader value object.

The file is ordered constants, functions, then tests.
"""

from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest

from crisol.domain.gguf import GgufHeader

HEADER = GgufHeader(
    architecture="qwen3",
    block_count=2,
    head_count=8,
    kv_heads_per_layer=(2, 2),
    key_length=128,
    value_length=128,
    context_length=4096,
    file_size_bytes=10,
)


def test_header_is_frozen() -> None:
    """
    A header cannot change after it is built.

    :returns: Nothing. Passes when assignment raises.
    :rtype: None
    """
    with pytest.raises(FrozenInstanceError):
        HEADER.block_count = 3  # type: ignore[misc]


def test_kv_elements_per_token_sums_the_layers() -> None:
    """
    Elements per token is sum(kv heads) * (key + value length).

    :returns: Nothing. Passes when 4 * 256 = 1024.
    :rtype: None
    """
    assert HEADER.kv_elements_per_token == 1024


def test_kv_heads_must_match_the_layer_count() -> None:
    """
    One KV head count per layer.

    :returns: Nothing. Passes when a mismatch raises ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="kv_heads_per_layer"):
        replace(HEADER, kv_heads_per_layer=(2,))


@pytest.mark.parametrize(
    "field",
    ["block_count", "head_count", "key_length", "value_length"],
)
def test_counts_must_be_positive(field: str) -> None:
    """
    Layers, heads and dimensions are at least 1.

    :param str field: The field to zero.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    changes: dict[str, Any] = {field: 0}
    with pytest.raises(ValueError, match=field):
        replace(HEADER, **changes)
