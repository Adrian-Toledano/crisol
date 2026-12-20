"""Tests for the KV cache size estimate.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.kv_estimate import (
    kv_bytes,
    kv_bytes_per_token,
)
from crisol.domain.gguf import GgufHeader

MIB = 1024**2


def header(heads: tuple[int, ...] = (8,) * 28) -> GgufHeader:
    """
    Build a Qwen3-1.7B-shaped header.

    :param tuple[int, ...] heads: KV heads per layer.
    :returns: The header.
    :rtype: GgufHeader
    """
    return GgufHeader("qwen3", len(heads), 16, heads, 128, 128, 40960, 1)


def test_bytes_per_token_f16() -> None:
    """
    Check f16 takes 2 bytes per element.

    :returns: None; a pass means 28*8*256*2 bytes.
    :rtype: None
    """
    assert kv_bytes_per_token(header(), "f16", "f16") == 28 * 8 * 256 * 2


def test_k_and_v_types_are_independent() -> None:
    """
    Check K and V are sized with their own type.

    :returns: None; a pass means f16 K plus q8_0 V.
    :rtype: None
    """
    per_side = 28 * 8 * 128
    expected = per_side * 2 + per_side * 34 // 32
    assert kv_bytes_per_token(header(), "f16", "q8_0") == expected


def test_total_scales_with_context() -> None:
    """
    Check q8_0 at 16384 gives 952 MiB (the fit-check calibration).

    :returns: None; a pass means 952 MiB exactly.
    :rtype: None
    """
    assert kv_bytes(header(), "q8_0", "q8_0", 16384) == 952 * MIB


def test_layers_without_attention_count_zero() -> None:
    """
    Check a hybrid layer with 0 KV heads adds nothing.

    :returns: None; a pass means half the layers, half the bytes.
    :rtype: None
    """
    hybrid = header((8, 0) * 14)
    full = kv_bytes(header(), "f16", "f16", 1000)
    assert kv_bytes(hybrid, "f16", "f16", 1000) == full // 2


def test_bad_input_raises() -> None:
    """
    Check an unknown type and a bad context raise.

    :returns: None; a pass means ValueError for both.
    :rtype: None
    """
    with pytest.raises(ValueError, match="cache type"):
        kv_bytes_per_token(header(), "q9_9", "f16")
    with pytest.raises(ValueError, match="context_length"):
        kv_bytes(header(), "f16", "f16", 0)
