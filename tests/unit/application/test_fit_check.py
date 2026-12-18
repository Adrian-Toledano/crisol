"""Tests for the VRAM fit check (plan Phase 4, commit 61).

The check is pure: sizes in, a frozen result out.

The file is ordered constants, functions, then tests.
"""

import dataclasses

import pytest

from crisol.application.fit_check import (
    OVERHEAD_BYTES,
    CacheType,
    EstimateKind,
    cache_type_from_flags,
    check_fit,
    uses_cpu_moe,
)

MIB = 1024**2
GIB = 1024**3
RTX_4060_BYTES = 8188 * MIB
CTX = 16384
# Qwen3-8B: 36 layers * 8 KV heads * (128 + 128).
ELEMENTS_8B = 36 * 8 * 256
WEIGHTS_8B_Q4 = 5_027_783_488
# Qwen3-1.7B: 28 layers * 8 KV heads * (128 + 128).
ELEMENTS_1_7B = 28 * 8 * 256
WEIGHTS_1_7B_Q8 = 1_834_426_016
TOLERANCE_BYTES = 150 * MIB
MEASURED_1_7B_Q8 = int(3.4 * GIB)
MEASURED_8B_Q4 = int(6.4 * GIB)


def test_measured_1_7b_fits_and_matches_measurement() -> None:
    """
    Check the 1.7B-Q8 estimate against the measured VRAM.

    :returns: None; a pass means it fits and is within tolerance.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_1_7B_Q8, ELEMENTS_1_7B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert result.fits
    assert abs(result.required_bytes - MEASURED_1_7B_Q8) <= TOLERANCE_BYTES


def test_measured_8b_fits_and_matches_measurement() -> None:
    """
    Check the 8B-Q4 estimate against the measured VRAM.

    :returns: None; a pass means it fits and is within tolerance.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert result.fits
    assert abs(result.required_bytes - MEASURED_8B_Q4) <= TOLERANCE_BYTES


def test_8b_at_131072_does_not_fit_and_does_not_raise() -> None:
    """
    Check that a too-large context returns fits=False.

    :returns: None; a pass means fits is False with a negative margin.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, 131072, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert not result.fits
    assert result.margin_bytes < 0
    assert "does not fit" in result.message


def test_margin_and_required_sum_correctly() -> None:
    """
    Check the arithmetic of the result fields.

    :returns: None; a pass means the parts add up exactly.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    parts = result.weights_bytes + result.kv_bytes + result.overhead_bytes
    assert result.required_bytes == parts
    assert result.margin_bytes == RTX_4060_BYTES - result.required_bytes
    assert result.overhead_bytes == OVERHEAD_BYTES


def test_8b_kv_bytes_match_hand_computation() -> None:
    """
    Check the 8B q8_0 KV bytes against 8*36*256 * ctx * 34/32.

    :returns: None; a pass means the value is exact.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert result.kv_bytes == 8 * 36 * 256 * CTX * 34 // 32
    assert result.kv_bytes == 1_283_457_024


def test_cache_type_sizes() -> None:
    """
    Check f16 is 2 bytes, q8_0 about half of it and q4_0 smaller.

    :returns: None; a pass means the byte counts follow the ratios.
    :rtype: None
    """

    def kv(cache: CacheType) -> int:
        return check_fit(
            WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, cache, RTX_4060_BYTES
        ).kv_bytes

    assert kv(CacheType.F16) == ELEMENTS_8B * CTX * 2
    assert kv(CacheType.Q4_0) == ELEMENTS_8B * CTX * 18 // 32
    assert kv(CacheType.F16) * 34 == kv(CacheType.Q8_0) * 64


def test_cpu_moe_is_not_estimated() -> None:
    """
    Check that an --n-cpu-moe model is flagged, not guessed.

    :returns: None; a pass means kind is not-estimated and fits is True.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4,
        ELEMENTS_8B,
        CTX,
        CacheType.Q8_0,
        1 * MIB,
        cpu_moe=True,
    )
    assert result.estimate_kind is EstimateKind.NOT_ESTIMATED
    assert result.fits
    assert "n-cpu-moe" in result.message


def test_full_estimate_kind_by_default() -> None:
    """
    Check the normal kind.

    :returns: None; a pass means the kind is FULL.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert result.estimate_kind is EstimateKind.FULL


def test_result_is_frozen() -> None:
    """
    Check the result cannot be mutated.

    :returns: None; a pass means assignment raises.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.fits = False  # type: ignore[misc]


@pytest.mark.parametrize(
    "args",
    [
        (0, ELEMENTS_8B, CTX, 1),
        (-1, ELEMENTS_8B, CTX, 1),
        (1, 0, CTX, 1),
        (1, ELEMENTS_8B, 0, 1),
        (1, ELEMENTS_8B, -5, 1),
        (1, ELEMENTS_8B, CTX, 0),
        (1, ELEMENTS_8B, CTX, -1),
    ],
)
def test_non_positive_inputs_are_rejected(args: tuple[int, ...]) -> None:
    """
    Check that zero or negative inputs raise ValueError.

    :param tuple[int, ...] args: Weights, elements, context, available.
    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    weights, elements, ctx, available = args
    with pytest.raises(ValueError, match="at least 1"):
        check_fit(weights, elements, ctx, CacheType.F16, available)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("--x 1", CacheType.F16),
        ("--cache-type-k q8_0 --cache-type-v q8_0", CacheType.Q8_0),
        ("-ctk q4_0 -ctv q4_0", CacheType.Q4_0),
        ("--cache-type-k=q8_0 --cache-type-v=q8_0", CacheType.Q8_0),
        ("--cache-type-k f16", CacheType.F16),
    ],
)
def test_cache_type_from_flags(text: str, expected: CacheType) -> None:
    """
    Check the cache type is read from the flags, default f16.

    :param str text: Flag text.
    :param CacheType expected: The expected type.
    :returns: None; a pass means the type matches.
    :rtype: None
    """
    assert cache_type_from_flags(text) is expected


@pytest.mark.parametrize(
    "text",
    ["--cache-type-k q8_0", "--cache-type-k q8_0 --cache-type-v q4_0"],
)
def test_cache_type_from_flags_rejects_mixed(text: str) -> None:
    """
    Check that different K and V types raise.

    :param str text: Flag text.
    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="differ"):
        cache_type_from_flags(text)


def test_cache_type_from_flags_rejects_unknown() -> None:
    """
    Check an unsupported type raises.

    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="unsupported"):
        cache_type_from_flags("-ctk bf16 -ctv bf16")


def test_uses_cpu_moe() -> None:
    """
    Check detection of --n-cpu-moe and --cpu-moe.

    :returns: None; a pass means both forms are found and others not.
    :rtype: None
    """
    assert uses_cpu_moe("--n-cpu-moe 20")
    assert uses_cpu_moe("--n-cpu-moe=20 -ngl 99")
    assert uses_cpu_moe("--cpu-moe")
    assert not uses_cpu_moe("-ngl 99 --ctx-size 4096")
