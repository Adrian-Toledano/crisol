"""Tests for the KV cache size estimate.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.kv_estimate import (
    kv_bytes,
    kv_bytes_per_token,
)
from crisol.domain.gguf import GgufHeader
from crisol.domain.sizes import MIB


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


ODD_HEADER = GgufHeader("odd", 1, 1, (1,), 3, 5, 100, 1)
# K has 3 * 7 = 21 elements and V has 5 * 7 = 35 at context 7. Expected
# whole bytes of 21 and 35 elements, worked by hand and rounded down.
K_BYTES = {
    "f32": 84,
    "f16": 42,
    "bf16": 42,
    "q8_0": 22,
    "q5_1": 15,
    "q5_0": 14,
    "q4_1": 13,
    "q4_0": 11,
    "iq4_nl": 11,
}
V_BYTES = {
    "f32": 140,
    "f16": 70,
    "bf16": 70,
    "q8_0": 37,
    "q5_1": 26,
    "q5_0": 24,
    "q4_1": 21,
    "q4_0": 19,
    "iq4_nl": 19,
}


@pytest.mark.parametrize("cache_type", sorted(K_BYTES))
def test_each_cache_type_has_its_hand_computed_k_size(
    cache_type: str,
) -> None:
    """
    The K side of every known type, with a V side of f32.

    :param str cache_type: The K cache type.
    :returns: None; a pass means 21 elements round down to the table
        value, K and V having different lengths.
    :rtype: None
    """
    total = kv_bytes(ODD_HEADER, cache_type, "f32", 7)
    assert total == K_BYTES[cache_type] + V_BYTES["f32"]


@pytest.mark.parametrize("cache_type", sorted(V_BYTES))
def test_each_cache_type_has_its_hand_computed_v_size(
    cache_type: str,
) -> None:
    """
    The V side of every known type, with a K side of f32.

    :param str cache_type: The V cache type.
    :returns: None; a pass means 35 elements round down to the table
        value, so a swap of K and V lengths would show.
    :rtype: None
    """
    total = kv_bytes(ODD_HEADER, "f32", cache_type, 7)
    assert total == K_BYTES["f32"] + V_BYTES[cache_type]


def test_unknown_cache_type_is_named_in_the_error() -> None:
    """
    An unknown type is refused on either side.

    :returns: None; a pass means ValueError names the type.
    :rtype: None
    """
    with pytest.raises(ValueError, match="q9"):
        kv_bytes(ODD_HEADER, "q9", "f16", 7)
    with pytest.raises(ValueError, match="q9"):
        kv_bytes(ODD_HEADER, "f16", "q9", 7)
    with pytest.raises(ValueError, match="at least 1"):
        kv_bytes(ODD_HEADER, "f16", "f16", 0)


def test_context_message_reads_in_full() -> None:
    """
    The refusal says what is expected.

    :returns: None; a pass means the whole message.
    :rtype: None
    """
    with pytest.raises(
        ValueError, match=r"^context_length must be at least 1$"
    ):
        kv_bytes(ODD_HEADER, "f16", "f16", 0)
