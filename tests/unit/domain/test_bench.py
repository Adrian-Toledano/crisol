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
    assert (result.peak_vram_mb, result.flags_fingerprint, result.at) == (
        4096,
        "abc",
        NOW,
    )


@pytest.mark.parametrize(
    ("model", "case", "vram", "fingerprint", "field"),
    [
        (" ", "c", 1, "f", "model"),
        ("m", "", 1, "f", "case"),
        ("m", "c", -1, "f", "peak_vram_mb"),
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

    :returns: Nothing. Passes when peak_vram_mb 0 is accepted.
    :rtype: None
    """
    assert BenchResult("m", "c", NO_TIMINGS, 0, "f", NOW).peak_vram_mb == 0


def test_bench_result_allows_unknown_vram() -> None:
    """
    No GPU reading is None, not an error.

    :returns: Nothing. Passes when peak_vram_mb None is accepted.
    :rtype: None
    """
    assert (
        BenchResult("m", "c", NO_TIMINGS, None, "f", NOW).peak_vram_mb is None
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
