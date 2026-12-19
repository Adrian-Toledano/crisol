"""Tests for the bench entities.

The file is ordered constants, then tests.
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from crisol.domain.bench import BenchCase, BenchResult
from crisol.domain.chat import Timings

NOW = datetime(2026, 12, 13, tzinfo=UTC)
NO_TIMINGS = Timings(None, None, None)


def test_bench_case_keeps_its_fields() -> None:
    """
    A case stores name, prompt and the token limit as given.

    :returns: Nothing. Passes when the three fields are kept.
    :rtype: None
    """
    case = BenchCase("short", "Say hi.", 64)
    assert (case.name, case.prompt, case.max_tokens) == (
        "short",
        "Say hi.",
        64,
    )


@pytest.mark.parametrize(
    ("name", "prompt", "max_tokens", "field"),
    [
        (" ", "p", 1, "name"),
        ("n", "\n", 1, "prompt"),
        ("n", "p", 0, "max_tokens"),
    ],
)
def test_bench_case_rejects_invalid_values(
    name: str, prompt: str, max_tokens: int, field: str
) -> None:
    """
    A blank name or prompt, or a limit below 1, is refused by field.

    :param str name: The name to try, from the table.
    :param str prompt: The prompt to try, from the table.
    :param int max_tokens: The limit to try, from the table.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        BenchCase(name, prompt, max_tokens)


def test_bench_result_keeps_its_fields() -> None:
    """
    A result stores every field as given.

    :returns: Nothing. Passes when each field reads back.
    :rtype: None
    """
    result = BenchResult("m", "short", NO_TIMINGS, 4096, "abc", NOW)
    assert (result.model, result.case, result.timings) == (
        "m",
        "short",
        NO_TIMINGS,
    )
    assert (
        result.vram_after_case_mb,
        result.flags_fingerprint,
        result.at,
    ) == (
        4096,
        "abc",
        NOW,
    )


@pytest.mark.parametrize(
    ("model", "case", "vram", "fingerprint", "field"),
    [
        (" ", "c", 1, "f", "model"),
        ("m", "", 1, "f", "case"),
        ("m", "c", -1, "f", "vram_after_case_mb"),
        ("m", "c", 1, " ", "flags_fingerprint"),
    ],
)
def test_bench_result_rejects_invalid_values(
    model: str, case: str, vram: int, fingerprint: str, field: str
) -> None:
    """
    Blank text or negative VRAM is refused, naming the field.

    :param str model: The model to try, from the table.
    :param str case: The case to try, from the table.
    :param int vram: The VRAM to try, from the table.
    :param str fingerprint: The fingerprint to try, from the table.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        BenchResult(model, case, NO_TIMINGS, vram, fingerprint, NOW)


def test_bench_result_allows_zero_vram() -> None:
    """
    Zero MiB is a valid reading (the limit is "0 or greater").

    :returns: Nothing. Passes when vram_after_case_mb 0 is accepted.
    :rtype: None
    """
    assert (
        BenchResult("m", "c", NO_TIMINGS, 0, "f", NOW).vram_after_case_mb == 0
    )


def test_bench_result_allows_unknown_vram() -> None:
    """
    No GPU reading is None, not an error.

    :returns: Nothing. Passes when vram_after_case_mb None is accepted.
    :rtype: None
    """
    assert (
        BenchResult("m", "c", NO_TIMINGS, None, "f", NOW).vram_after_case_mb
        is None
    )


def test_bench_result_defaults_the_new_fields() -> None:
    """
    A result built the old way leaves the new fields unknown.

    :returns: Nothing. Passes when think, ctx, baseline are None and the
        preset and build are empty.
    :rtype: None
    """
    result = BenchResult("m", "c", NO_TIMINGS, 1, "f", NOW)
    assert (result.think, result.ctx, result.vram_baseline_mb) == (
        None,
        None,
        None,
    )
    assert (result.preset, result.server_build) == ("", "")


def test_bench_result_keeps_the_new_fields() -> None:
    """
    Think, ctx, preset, memory baseline and server build read back.

    :returns: Nothing. Passes when each new field equals what was given.
    :rtype: None
    """
    result = BenchResult(
        "m:agent",
        "c",
        NO_TIMINGS,
        1,
        "f",
        NOW,
        think=False,
        ctx=16384,
        preset="agent",
        vram_baseline_mb=448,
        server_build="b1234",
    )
    assert (result.think, result.ctx, result.preset) == (False, 16384, "agent")
    assert (result.vram_baseline_mb, result.server_build) == (448, "b1234")


@pytest.mark.parametrize(
    ("ctx", "baseline", "field"),
    [(0, 1, "ctx"), (1, -1, "vram_baseline_mb")],
)
def test_bench_result_rejects_invalid_new_values(
    ctx: int, baseline: int, field: str
) -> None:
    """
    A context below 1 or a negative baseline is refused, naming the field.

    :param int ctx: The context to try, from the table.
    :param int baseline: The baseline to try, from the table.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        BenchResult(
            "m",
            "c",
            NO_TIMINGS,
            1,
            "f",
            NOW,
            ctx=ctx,
            vram_baseline_mb=baseline,
        )


def test_bench_entities_cannot_be_modified() -> None:
    """
    Cases and results are frozen.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    case = BenchCase("n", "p", 1)
    with pytest.raises(FrozenInstanceError):
        case.name = "x"  # type: ignore[misc]


def test_bench_result_defaults_to_one_repeat_without_spread() -> None:
    """
    A result built the old way is a single measurement.

    :returns: Nothing. Passes when repeats is 1 and both spreads are None.
    :rtype: None
    """
    result = BenchResult("m", "c", NO_TIMINGS, 1, "f", NOW)
    assert result.repeats == 1
    assert (result.gen_spread_pct, result.prompt_spread_pct) == (None, None)


def test_bench_result_keeps_repeats_and_spreads() -> None:
    """
    The repeat count and the two spreads read back as given.

    :returns: Nothing. Passes when each field equals what was given.
    :rtype: None
    """
    result = BenchResult(
        "m",
        "c",
        NO_TIMINGS,
        1,
        "f",
        NOW,
        repeats=3,
        gen_spread_pct=1.5,
        prompt_spread_pct=0.0,
    )
    assert result.repeats == 3
    assert (result.gen_spread_pct, result.prompt_spread_pct) == (1.5, 0.0)


@pytest.mark.parametrize(
    ("repeats", "gen", "prompt", "field"),
    [
        (0, None, None, "repeats"),
        (3, -0.1, None, "gen_spread_pct"),
        (3, None, -0.1, "prompt_spread_pct"),
    ],
)
def test_bench_result_rejects_invalid_repeats_and_spreads(
    repeats: int, gen: float | None, prompt: float | None, field: str
) -> None:
    """
    Fewer than 1 repeat or a negative spread is refused, naming the field.

    :param int repeats: The repeat count to try, from the table.
    :param float | None gen: The generation spread to try.
    :param float | None prompt: The prompt spread to try.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        BenchResult(
            "m",
            "c",
            NO_TIMINGS,
            1,
            "f",
            NOW,
            repeats=repeats,
            gen_spread_pct=gen,
            prompt_spread_pct=prompt,
        )
