"""Phase means and energy per token from timed sensor samples.

Formulas:

- Per phase (prefill, decode): the mean and the maximum of the power and
  of the temperature over the samples of that phase.
- Energy per token (J/token) = mean decode power (W) x decode time (s)
  / generated tokens. The prefill phase is reported apart because it
  draws differently.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from crisol.domain.tuning_runs import Phase, SensorSample


@dataclass(frozen=True, slots=True)
class PhaseStats:
    """
    Mean and max of the sensor readings of one phase.

    :ivar Phase phase: The phase.
    :ivar int count: The number of samples, at least 1.
    :ivar float | None mean_power_w: Mean power in watts over the
        samples that have one; None when none has.
    :ivar float | None max_power_w: Highest power in watts; None when no
        sample has one.
    :ivar float mean_temp_c: Mean temperature in degrees C.
    :ivar float max_temp_c: Highest temperature in degrees C.
    """

    phase: Phase
    count: int
    mean_power_w: float | None
    max_power_w: float | None
    mean_temp_c: float
    max_temp_c: float


def phase_stats(
    samples: Sequence[SensorSample], phase: Phase
) -> PhaseStats | None:
    """
    Summarize the samples of one phase.

    :param Sequence[SensorSample] samples: The samples of a request.
    :param Phase phase: The phase to keep.
    :returns: The stats, or None when the phase has no sample.
    :rtype: PhaseStats | None
    """
    chosen = [s.reading for s in samples if s.phase is phase]
    if not chosen:
        return None
    powers = [r.power_w for r in chosen if r.power_w is not None]
    temps = [r.temp_c for r in chosen]
    count = len(chosen)
    return PhaseStats(
        phase=phase,
        count=count,
        mean_power_w=sum(powers) / len(powers) if powers else None,
        max_power_w=max(powers) if powers else None,
        mean_temp_c=sum(temps) / count,
        max_temp_c=max(temps),
    )


def energy_per_token(
    samples: Sequence[SensorSample], decode_time_s: float, tokens: int
) -> float | None:
    """
    Compute J/token = mean decode power x decode time / tokens.

    :param Sequence[SensorSample] samples: The samples of a request.
    :param float decode_time_s: Seconds spent decoding, zero or more.
    :param int tokens: Tokens generated, at least 1.
    :returns: Joules per token, or None without decode samples or
        without a decode power.
    :rtype: float | None
    :raises ValueError: If `tokens` is below 1 or the time is negative.
    """
    if tokens < 1:
        raise ValueError("tokens must be at least 1")
    if decode_time_s < 0:
        raise ValueError("decode_time_s must be zero or more")
    decode = phase_stats(samples, Phase.DECODE)
    if decode is None or decode.mean_power_w is None:
        return None
    return decode.mean_power_w * decode_time_s / tokens
