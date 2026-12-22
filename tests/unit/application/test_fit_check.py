"""Tests for the VRAM fit check (plan Phase 4, commit 61).

The check is pure: sizes in, a frozen result out.

The file is ordered constants, functions, then tests.
"""

import dataclasses

import pytest

from crisol.application.fit_check import (
    CPU_RAM_HEADROOM,
    OVERHEAD_BYTES,
    CacheType,
    EstimateKind,
    build_message,
    cache_type_from_flags,
    check_fit,
    uses_cpu_moe,
)
from crisol.domain.sizes import GIB, MIB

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


def test_calibration_check_1_7b_q8_matches_measurement() -> None:
    """
    Calibration check: the 1.7B-Q8 estimate against the measured VRAM.

    The overhead constant was fitted to this model and the 8B-Q4, so
    this is not an independent validation.

    :returns: None; a pass means it fits and is within tolerance.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_1_7B_Q8, ELEMENTS_1_7B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert result.fits
    assert abs(result.required_bytes - MEASURED_1_7B_Q8) <= TOLERANCE_BYTES


def test_calibration_check_8b_q4_matches_measurement() -> None:
    """
    Calibration check: the 8B-Q4 estimate against the measured VRAM.

    The overhead constant was fitted to this model and the 1.7B-Q8, so
    this is not an independent validation.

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
    assert result.available_bytes == 1 * MIB
    assert result.message.startswith(
        "not estimated: the model uses --n-cpu-moe"
    )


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


def test_exact_boundary_fits_with_zero_spare() -> None:
    """
    Check that required equal to available fits.

    :returns: None; a pass means fits is True and the message is exact.
    :rtype: None
    """
    required = (100 + 1 + 656) * MIB
    result = check_fit(100 * MIB, 512, 1024, CacheType.F16, required)
    assert result.required_bytes == required
    assert result.margin_bytes == 0
    assert result.fits
    assert result.message == (
        "fits: needs about 757 MiB of 757 MiB, 0 MiB to spare"
    )


def test_one_byte_short_does_not_fit() -> None:
    """
    Check that one byte less than required does not fit.

    :returns: None; a pass means fits is False and margin is -1.
    :rtype: None
    """
    required = (100 + 1 + 656) * MIB
    result = check_fit(100 * MIB, 512, 1024, CacheType.F16, required - 1)
    assert result.margin_bytes == -1
    assert not result.fits


def test_does_not_fit_message_is_exact() -> None:
    """
    Check the full text of the does-not-fit message.

    :returns: None; a pass means short-by is positive and rounded down.
    :rtype: None
    """
    required = (100 + 1 + 656) * MIB
    available = required - 3 * MIB - 5
    result = check_fit(100 * MIB, 512, 1024, CacheType.F16, available)
    assert result.message == (
        "does not fit: needs about 757 MiB of 753 MiB, short by 3 MiB"
    )


def test_fits_message_rounds_down_to_whole_mib() -> None:
    """
    Check the spare space is rounded down in the fits message.

    :returns: None; a pass means 2 MiB plus 5 bytes reads as 2 MiB.
    :rtype: None
    """
    required = (100 + 1 + 656) * MIB
    available = required + 2 * MIB + 5
    result = check_fit(100 * MIB, 512, 1024, CacheType.F16, available)
    assert result.message == (
        "fits: needs about 757 MiB of 759 MiB, 2 MiB to spare"
    )


def test_q8_0_kv_bytes_of_a_small_context_are_padded_and_exact() -> None:
    """
    Check a context of 31 is padded to 256 before the q8_0 formula.

    :returns: None; a pass means 256 * 34 / 32 = 272 exactly.
    :rtype: None
    """
    result = check_fit(1, 1, 31, CacheType.Q8_0, MIB)
    assert result.kv_bytes == 272


@pytest.mark.parametrize(
    "text",
    ["--no--cpu-moe", "--cpu-moe-foo", "x--n-cpu-moe 3", "--n-cpu-moes"],
)
def test_uses_cpu_moe_rejects_lookalikes(text: str) -> None:
    """
    Check that look-alike flags are not read as cpu-moe.

    :param str text: Flag text.
    :returns: None; a pass means the result is False.
    :rtype: None
    """
    assert not uses_cpu_moe(text)


def test_cache_type_flag_must_start_a_token() -> None:
    """
    Check that `x--cache-type-k` is not read as the K flag.

    :returns: None; a pass means the default f16 is returned.
    :rtype: None
    """
    assert cache_type_from_flags("x--cache-type-k q4_0") is CacheType.F16


@pytest.mark.parametrize(
    "text",
    [
        "--cache-type-k q4_0 --cache-type-k q8_0 -ctv q8_0",
        "-ctk q4_0 --cache-type-k q8_0 -ctv q8_0",
        "--cache-type-k q4_0 -ctk q8_0 -ctv q8_0",
        "-ctk q8_0 --cache-type-v q4_0 -ctv q8_0",
    ],
)
def test_last_cache_flag_wins_across_spellings(text: str) -> None:
    """
    Check the last occurrence overall wins, whatever the spelling.

    :param str text: Flag text.
    :returns: None; a pass means the type is q8_0.
    :rtype: None
    """
    assert cache_type_from_flags(text) is CacheType.Q8_0


def test_a_short_flag_with_the_value_glued_on_is_not_read() -> None:
    """
    `-ctkq8_0` is not the flag `-ctk`; the default f16 stays.

    :returns: Nothing. Passes when the type is f16.
    :rtype: None
    """
    assert cache_type_from_flags("-ctkq8_0 -ctvq8_0") is CacheType.F16


def test_any_whitespace_may_separate_a_flag_from_its_value() -> None:
    """
    A tab or several spaces work like one space.

    :returns: Nothing. Passes when both give q8_0.
    :rtype: None
    """
    text = "--cache-type-k\tq8_0 --cache-type-v   q8_0"
    assert cache_type_from_flags(text) is CacheType.Q8_0
    assert cache_type_from_flags("-ctk  q4_0 -ctv\tq4_0") is CacheType.Q4_0


def test_kv_bytes_use_the_context_the_server_allocates() -> None:
    """
    Check that a context off a multiple of 256 is rounded up first.

    :returns: None; a pass means 2896 gives the bytes of 3072 tokens.
    :rtype: None
    """
    odd = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, 2896, CacheType.Q8_0, RTX_4060_BYTES
    )
    padded = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, 3072, CacheType.Q8_0, RTX_4060_BYTES
    )
    assert odd.kv_bytes == padded.kv_bytes


def test_on_cpu_there_is_no_cuda_overhead_and_the_message_names_ram() -> None:
    """
    With `on_cpu` the overhead is zero and the message talks about RAM.

    :returns: None; a pass means required is weights plus KV, the overhead
        is zero and the message says RAM and not VRAM.
    :rtype: None
    """
    gpu = check_fit(
        WEIGHTS_1_7B_Q8, ELEMENTS_1_7B, CTX, CacheType.Q8_0, RTX_4060_BYTES
    )
    cpu = check_fit(
        WEIGHTS_1_7B_Q8,
        ELEMENTS_1_7B,
        CTX,
        CacheType.Q8_0,
        RTX_4060_BYTES,
        on_cpu=True,
    )
    assert cpu.overhead_bytes == 0
    assert cpu.required_bytes == gpu.required_bytes - OVERHEAD_BYTES
    assert "RAM" in cpu.message
    assert "VRAM" not in cpu.message


def test_on_cpu_does_not_fit_names_ram() -> None:
    """
    A model larger than the RAM is refused and the message names RAM.

    :returns: None; a pass means fits is False and the text says RAM.
    :rtype: None
    """
    result = check_fit(
        WEIGHTS_8B_Q4, ELEMENTS_8B, CTX, CacheType.Q8_0, 1 * GIB, on_cpu=True
    )
    assert not result.fits
    assert "does not fit" in result.message
    assert "RAM" in result.message


def test_on_cpu_the_budget_is_eighty_percent_of_total_ram() -> None:
    """
    A model that needs 90 percent of the RAM does not fit on the CPU, and
    the message says where the budget comes from.

    :returns: None; a pass means the budget is 80 percent of the total, the
        model is refused and the message states "80 percent of total RAM".
    :rtype: None
    """
    need = check_fit(
        WEIGHTS_1_7B_Q8,
        ELEMENTS_1_7B,
        CTX,
        CacheType.Q8_0,
        RTX_4060_BYTES,
        on_cpu=True,
    ).required_bytes
    total = need * 10 // 9
    result = check_fit(
        WEIGHTS_1_7B_Q8,
        ELEMENTS_1_7B,
        CTX,
        CacheType.Q8_0,
        total,
        on_cpu=True,
    )
    assert result.available_bytes == int(total * CPU_RAM_HEADROOM)
    assert not result.fits
    assert "80 percent of total RAM" in result.message
    assert "VRAM" not in result.message


def test_build_message_names_no_memory_by_default() -> None:
    """
    Called without a memory name, the message leaves the memory unnamed.

    :returns: None; a pass means the offered amount ends at `MiB`.
    :rtype: None
    """
    message = build_message(EstimateKind.FULL, 10 * MIB, 4 * MIB, -6 * MIB)
    assert message == (
        "does not fit: needs about 10 MiB of 4 MiB, short by 6 MiB"
    )
