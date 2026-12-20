"""Tests for free VRAM and the extra context that still fits.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.free_vram import (
    extra_context_tokens,
    free_vram_mb,
)
from crisol.domain.gguf import GgufHeader
from crisol.domain.tuning_runs import GpuReading

HEADER = GgufHeader("qwen3", 28, 16, (8,) * 28, 128, 128, 40960, 1)
MIB = 1024**2


def reading(used: int, total: int) -> GpuReading:
    """
    Build a reading with the given memory.

    :param int used: MiB in use.
    :param int total: MiB in total.
    :returns: The reading.
    :rtype: GpuReading
    """
    return GpuReading(1.0, 1.0, 1, 1, 1, 1, (), used, total)


def test_free_vram_is_total_minus_used() -> None:
    """
    Check free = total - used.

    :returns: None; a pass means 8188 - 3500 = 4688.
    :rtype: None
    """
    assert free_vram_mb(reading(3500, 8188)) == 4688


def test_extra_tokens_fill_the_free_memory() -> None:
    """
    Check the tokens are free bytes over the bytes per token.

    :returns: None; a pass means 1 MiB of q8_0 holds 1 MiB // 15232.
    :rtype: None
    """
    per_token = 28 * 8 * 256 * 34 // 32
    tokens = extra_context_tokens(1, HEADER, "q8_0", "q8_0", 0)
    assert tokens == MIB // per_token


def test_reserve_is_kept_back() -> None:
    """
    Check the reserve is subtracted and never goes below zero.

    :returns: None; a pass means 0 tokens when the reserve is bigger.
    :rtype: None
    """
    more = extra_context_tokens(1000, HEADER, "f16", "f16", 0)
    less = extra_context_tokens(1000, HEADER, "f16", "f16", 500)
    assert less < more
    assert extra_context_tokens(100, HEADER, "f16", "f16", 500) == 0


def test_negative_numbers_raise() -> None:
    """
    Check negative free memory or reserve raises.

    :returns: None; a pass means ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="free_mb"):
        extra_context_tokens(-1, HEADER, "f16", "f16", 0)
    with pytest.raises(ValueError, match="reserve_mb"):
        extra_context_tokens(1, HEADER, "f16", "f16", -1)
