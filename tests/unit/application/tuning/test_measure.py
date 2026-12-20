"""Tests for measuring one request with the sensor read between chunks.

The file is ordered constants, then tests.
"""

from collections.abc import Sequence

from crisol.application.tuning.measure import (
    RequestMeasure,
    measure_request,
    summarize,
)
from crisol.domain.chat import Timings
from crisol.domain.tuning_runs import GpuReading, Phase, SensorSample
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from tests.unit.application.tuning.runner_support import (
    FakeClock,
    ScriptedProvider,
    make_chunks,
    make_reading,
    make_request,
)


def measure(
    every: float = 0.25,
    readings: Sequence[GpuReading | None] | None = None,
    step: float = 0.1,
) -> tuple[RequestMeasure, FakeGpuSensor]:
    """
    Measure a scripted request.

    :param float every: The sample period.
    :param Sequence[GpuReading | None] | None readings: Sensor script.
    :param float step: Seconds between chunks.
    :returns: The measure and the sensor.
    :rtype: tuple[RequestMeasure, FakeGpuSensor]
    """
    clock = FakeClock()
    provider = ScriptedProvider(clock, step, make_chunks())
    sensor = FakeGpuSensor(readings or [make_reading()])
    result = measure_request(provider, sensor, make_request(), every, clock)
    return result, sensor


def sample(
    at: float, phase: Phase, power: float | None = 100.0
) -> SensorSample:
    """
    Build a sample.

    :param float at: Seconds into the request.
    :param Phase phase: Its phase.
    :param float | None power: Watts, None when unavailable.
    :returns: The sample.
    :rtype: SensorSample
    """
    return SensorSample(at, phase, make_reading(power=power))


def fake_measure(
    samples: tuple[SensorSample, ...] = (),
    gen: float | None = 100.0,
    first: float | None = 0.2,
    wall: float = 1.2,
    tokens: int = 100,
) -> RequestMeasure:
    """
    Build a request measure by hand.

    :param tuple[SensorSample, ...] samples: Its samples.
    :param float | None gen: Generation speed.
    :param float | None first: Seconds to the first text.
    :param float wall: Total seconds.
    :param int tokens: Completion tokens.
    :returns: The measure.
    :rtype: RequestMeasure
    """
    return RequestMeasure(
        Timings(1000.0, gen, None), "b1", wall, first, tokens, samples
    )


def test_reads_the_sensor_once_per_period_not_every_chunk() -> None:
    """
    Specify that the sensor is read when the period has passed.

    Seven chunks arrive 0.1 s apart (0.7 s); with a 0.25 s period the
    reads happen at 0.1, 0.4 and 0.7 s.

    :returns: None when a pass means exactly three reads were made.
    :rtype: None
    """
    result, sensor = measure(every=0.25)
    assert sensor.reads == 3
    assert len(result.samples) == 3


def test_a_sample_is_prefill_until_the_first_text() -> None:
    """
    Specify the phase tag: the empty first chunk is still prefill.

    :returns: None when a pass means the read after only an empty chunk is
        prefill and a later read is decode.
    :rtype: None
    """
    result, _ = measure(every=0.05)
    phases = [s.phase for s in result.samples]
    assert phases[0] is Phase.PREFILL
    assert phases[-1] is Phase.DECODE


def test_reports_timings_build_tokens_and_first_text() -> None:
    """
    Specify what is taken from the stream.

    :returns: None when a pass means the last chunk's numbers and the time
        of the first text (the second chunk, 0.2 s) are kept.
    :rtype: None
    """
    result, _ = measure()
    assert result.timings.gen_tps == 100.0
    assert result.server_build == "b13119"
    assert result.completion_tokens == 5
    assert result.first_text_s is not None
    assert abs(result.first_text_s - 0.2) < 1e-9


def test_a_sensor_that_returns_none_gives_no_samples() -> None:
    """
    Specify that a failed read adds no sample and the stream goes on.

    :returns: None when a pass means the samples are empty and the speed
        is still reported.
    :rtype: None
    """
    result, _ = measure(readings=[None])
    assert result.samples == ()
    assert result.timings.gen_tps == 100.0


def test_summarize_takes_medians_of_request_values() -> None:
    """
    Specify that speeds are medians over the requests.

    :returns: None when a pass means the median of 90, 100 and 120 is 100.
    :rtype: None
    """
    runs = [fake_measure(gen=v) for v in (90.0, 100.0, 120.0)]
    values = dict(summarize(runs, ("gen_tps", "ttft_s")))
    assert values["gen_tps"] == 100.0
    assert values["ttft_s"] == 0.2


def test_summarize_uses_only_decode_samples_for_the_sensor() -> None:
    """
    Specify that sensor responses ignore prefill samples.

    :returns: None when a pass means the peak temperature comes from the
        decode sample only.
    :rtype: None
    """
    hot_prefill = SensorSample(0.0, Phase.PREFILL, make_reading(temp=90.0))
    cool = SensorSample(0.5, Phase.DECODE, make_reading(temp=60.0, used=3000))
    values = dict(
        summarize(
            [fake_measure((hot_prefill, cool))],
            ("gpu_temp_c", "vram_used_mb", "vram_free_mb"),
        )
    )
    assert values == {
        "gpu_temp_c": 60.0,
        "vram_used_mb": 3000.0,
        "vram_free_mb": 5192.0,
    }


def test_throttle_share_ignores_an_idle_gpu() -> None:
    """
    Specify that only real throttle reasons count.

    :returns: None when a pass means one of two decode samples with a real
        reason gives 0.5 and the idle reason counts for nothing.
    :rtype: None
    """
    idle = SensorSample(0.4, Phase.DECODE, make_reading(reasons=("gpu_idle",)))
    capped = SensorSample(
        0.5, Phase.DECODE, make_reading(reasons=("sw_power_cap",))
    )
    values = dict(
        summarize([fake_measure((idle, capped))], ("throttle_share",))
    )
    assert values["throttle_share"] == 0.5


def test_power_and_energy_are_left_out_when_power_is_none() -> None:
    """
    Specify the unavailable power case: no value, not a zero.

    :returns: None when a pass means power_w and energy_j_per_token are
        absent while the temperature is still there.
    :rtype: None
    """
    zero = sample(0.5, Phase.DECODE, power=None)
    names = ("power_w", "energy_j_per_token", "gpu_temp_c")
    values = dict(summarize([fake_measure((zero,))], names))
    assert set(values) == {"gpu_temp_c"}


def test_energy_is_mean_power_times_decode_time_per_token() -> None:
    """
    Specify energy per token when power is known.

    :returns: None when a pass means 100 W for 1.0 s over 100 tokens gives
        1.0 J/token.
    :rtype: None
    """
    decode = sample(0.5, Phase.DECODE, power=100.0)
    values = dict(
        summarize([fake_measure((decode,))], ("power_w", "energy_j_per_token"))
    )
    assert values["power_w"] == 100.0
    assert abs(values["energy_j_per_token"] - 1.0) < 1e-9


def test_an_unknown_response_name_is_ignored() -> None:
    """
    Specify that a name this module does not compute is skipped.

    :returns: None when a pass means a computed name gives no pair.
    :rtype: None
    """
    assert summarize([fake_measure()], ("kv_cache_est_mb",)) == ()
