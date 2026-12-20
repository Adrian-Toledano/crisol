"""Tests for the phase means and energy per token.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.energy import (
    PhaseStats,
    energy_per_token,
    phase_stats,
)
from crisol.domain.tuning_runs import GpuReading, Phase, SensorSample


def sample(
    at_s: float, phase: Phase, power: float | None, temp: float
) -> SensorSample:
    """
    Build a sample with the given power and temperature.

    :param float at_s: Seconds since the request started.
    :param Phase phase: The phase.
    :param float | None power: Power in watts, None when unknown.
    :param float temp: Temperature in degrees C.
    :returns: The sample.
    :rtype: SensorSample
    """
    reading = GpuReading(power, temp, 1, 1, 1, 1, (), 1, 2)
    return SensorSample(at_s, phase, reading)


SAMPLES = (
    sample(0.0, Phase.PREFILL, 100.0, 50.0),
    sample(0.5, Phase.PREFILL, 140.0, 54.0),
    sample(1.0, Phase.DECODE, 60.0, 60.0),
    sample(1.5, Phase.DECODE, 80.0, 62.0),
    sample(2.0, Phase.DECODE, 100.0, 70.0),
)


def test_phase_stats_mean_and_max_per_phase() -> None:
    """
    Check the mean and max of each phase use only that phase.

    :returns: None; a pass means prefill and decode are separate.
    :rtype: None
    """
    decode = phase_stats(SAMPLES, Phase.DECODE)
    prefill = phase_stats(SAMPLES, Phase.PREFILL)
    assert decode == PhaseStats(Phase.DECODE, 3, 80.0, 100.0, 64.0, 70.0)
    assert prefill == PhaseStats(Phase.PREFILL, 2, 120.0, 140.0, 52.0, 54.0)


def test_phase_stats_skip_unavailable_power() -> None:
    """
    Check None powers are left out of the mean and the max.

    :returns: None; a pass means the mean uses only the known powers and
        all-None powers give a None mean and max.
    :rtype: None
    """
    mixed = (
        sample(0.0, Phase.DECODE, 60.0, 60.0),
        sample(0.5, Phase.DECODE, None, 62.0),
    )
    stats = phase_stats(mixed, Phase.DECODE)
    assert stats == PhaseStats(Phase.DECODE, 2, 60.0, 60.0, 61.0, 62.0)
    unknown = phase_stats(mixed[1:], Phase.DECODE)
    assert unknown == PhaseStats(Phase.DECODE, 1, None, None, 62.0, 62.0)
    assert energy_per_token(mixed[1:], 1.0, 1) is None


def test_phase_stats_none_without_samples() -> None:
    """
    Check a phase with no samples gives no stats.

    :returns: None; a pass means None, not zeros.
    :rtype: None
    """
    only_prefill = SAMPLES[:2]
    assert phase_stats(only_prefill, Phase.DECODE) is None
    assert phase_stats((), Phase.PREFILL) is None


def test_energy_per_token_is_mean_decode_power_times_time() -> None:
    """
    Check energy = mean decode power x decode time / tokens.

    :returns: None; a pass means 80 W x 4 s / 160 tokens = 2 J.
    :rtype: None
    """
    assert energy_per_token(SAMPLES, 4.0, 160) == pytest.approx(2.0)


def test_energy_per_token_none_without_decode_samples() -> None:
    """
    Check no decode samples gives None.

    :returns: None; a pass means the energy is unknown, not zero.
    :rtype: None
    """
    assert energy_per_token(SAMPLES[:2], 4.0, 160) is None


def test_energy_per_token_rejects_bad_numbers() -> None:
    """
    Check zero tokens and negative time raise.

    :returns: None; a pass means ValueError for both.
    :rtype: None
    """
    with pytest.raises(ValueError, match="tokens"):
        energy_per_token(SAMPLES, 4.0, 0)
    with pytest.raises(ValueError, match="decode_time_s"):
        energy_per_token(SAMPLES, -1.0, 10)


def test_zero_decode_time_gives_zero_joules() -> None:
    """
    No time spent decoding costs no energy, and is not an error.

    :returns: None; a pass means 0.0, and a one-token minimum is accepted.
    :rtype: None
    """
    assert energy_per_token(SAMPLES, 0.0, 1) == 0.0


def test_energy_error_messages_name_the_bad_number() -> None:
    """
    Each bad input is refused with its own message.

    :returns: None; a pass means the message names tokens or the time.
    :rtype: None
    """
    with pytest.raises(ValueError, match="tokens"):
        energy_per_token(SAMPLES, 1.0, 0)
    with pytest.raises(ValueError, match="decode_time_s"):
        energy_per_token(SAMPLES, -0.1, 1)


def test_energy_messages_read_in_full() -> None:
    """
    Each refusal names the number and the rule.

    :returns: None; a pass means the whole message of both.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^tokens must be at least 1$"):
        energy_per_token(SAMPLES, 1.0, 0)
    with pytest.raises(
        ValueError, match=r"^decode_time_s must be zero or more$"
    ):
        energy_per_token(SAMPLES, -1.0, 1)
