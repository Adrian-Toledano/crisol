"""Tests for measuring one request with the sensor read between chunks.

The file is ordered constants, then tests.
"""

from collections.abc import Sequence

import pytest

from crisol.application.tuning.measure import (
    RequestMeasure,
    measure_request,
    summarize,
)
from crisol.domain.chat import ChatChunk, Timings, Usage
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
    begin: float = 0.0,
    chunks: list[ChatChunk] | None = None,
) -> tuple[RequestMeasure, FakeGpuSensor]:
    """
    Measure a scripted request.

    :param float every: The sample period.
    :param Sequence[GpuReading | None] | None readings: Sensor script.
    :param float step: Seconds between chunks.
    :param float begin: The value the fake clock starts at.
    :param list[ChatChunk] | None chunks: The stream, or the default one.
    :returns: The measure and the sensor.
    :rtype: tuple[RequestMeasure, FakeGpuSensor]
    """
    clock = FakeClock(begin)
    provider = ScriptedProvider(
        clock, step, make_chunks() if chunks is None else chunks
    )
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


def test_times_are_counted_from_the_start_of_the_request() -> None:
    """
    Specify that the clock origin does not matter.

    :returns: None when a pass means that on a clock that starts at 1000 s
        the first text is at 0.2 s, the first sample at 0.1 s and the
        whole request lasts 0.7 s.
    :rtype: None
    """
    result, _ = measure(begin=1000.0)
    assert result.first_text_s is not None
    assert abs(result.first_text_s - 0.2) < 1e-9
    assert abs(result.samples[0].at_s - 0.1) < 1e-9
    assert abs(result.wall_s - 0.7) < 1e-9


def test_a_read_is_taken_when_exactly_the_period_has_passed() -> None:
    """
    Specify the edge of the sample period.

    :returns: None when a pass means that with chunks 0.5 s apart and a
        0.5 s period every one of the seven chunks gets a read.
    :rtype: None
    """
    result, sensor = measure(every=0.5, step=0.5)
    assert sensor.reads == 7
    assert [s.at_s for s in result.samples] == [
        0.5,
        1.0,
        1.5,
        2.0,
        2.5,
        3.0,
        3.5,
    ]


def test_a_first_chunk_with_text_makes_its_own_sample_decode() -> None:
    """
    Specify the phase of a read right after the first text.

    :returns: None when a pass means a first chunk with reply text and one
        with only thinking text both give a first text time and a decode
        first sample, and an empty first chunk gives a prefill one.
    :rtype: None
    """
    last = ChatChunk("", True, usage=Usage(10, 2))
    reply = [ChatChunk("x", False), ChatChunk("y", False), last]
    thought = [
        ChatChunk("", False, reasoning="hm"),
        ChatChunk("y", False),
        last,
    ]
    empty = [ChatChunk("", False), ChatChunk("y", False), last]
    first_phases = []
    for chunks in (reply, thought, empty):
        result, _ = measure(every=0.05, chunks=chunks)
        first_phases.append((result.samples[0].phase, result.first_text_s))
    assert first_phases[0][0] is Phase.DECODE
    assert first_phases[1][0] is Phase.DECODE
    assert first_phases[2][0] is Phase.PREFILL
    assert first_phases[0][1] is not None
    assert first_phases[1][1] is not None
    assert abs((first_phases[0][1] or 0) - 0.1) < 1e-9
    assert abs((first_phases[1][1] or 0) - 0.1) < 1e-9


def test_an_empty_stream_gives_an_empty_measure() -> None:
    """
    Specify the measure of a request that returned no chunk.

    :returns: None when a pass means unknown timings, no build, no tokens,
        no first text and no samples.
    :rtype: None
    """
    result, _ = measure(chunks=[])
    assert result.timings == Timings(None, None, None)
    assert result.server_build == ""
    assert result.completion_tokens == 0
    assert result.first_text_s is None
    assert result.samples == ()
    assert result.wall_s == 0.0


def test_a_last_chunk_without_timings_or_usage_gives_unknowns() -> None:
    """
    Specify the measure when the server sent no numbers.

    :returns: None when a pass means unknown timings and zero tokens.
    :rtype: None
    """
    result, _ = measure(chunks=[ChatChunk("x", False), ChatChunk("", True)])
    assert result.timings == Timings(None, None, None)
    assert result.completion_tokens == 0
    assert result.server_build == ""


def test_summarize_reports_the_prompt_speed_apart_from_generation() -> None:
    """
    Specify that `prompt_tps` is its own response.

    :returns: None when a pass means 1000 prompt tokens per second and
        100 generated tokens per second are reported separately.
    :rtype: None
    """
    values = dict(summarize([fake_measure()], ("prompt_tps", "gen_tps")))
    assert values == {"prompt_tps": 1000.0, "gen_tps": 100.0}


def test_a_response_no_request_reported_is_left_out() -> None:
    """
    Specify that medians of nothing are not reported.

    :returns: None when a pass means no generation speed and no first text
        leave both responses out.
    :rtype: None
    """
    unknown = fake_measure(gen=None, first=None)
    assert summarize([unknown], ("gen_tps", "ttft_s")) == ()


def decode_samples() -> tuple[SensorSample, ...]:
    """
    Build decode samples that differ in every field, and a prefill one.

    :returns: Three decode samples (the second without power) and one
        hot, high-power prefill sample.
    :rtype: tuple[SensorSample, ...]
    """
    return (
        SensorSample(
            0.0, Phase.PREFILL, make_reading(500.0, 95.0, 7000, (), 2100)
        ),
        SensorSample(
            0.3, Phase.DECODE, make_reading(100.0, 60.0, 3000, (), 1500)
        ),
        SensorSample(
            0.6, Phase.DECODE, make_reading(None, 70.0, 5000, (), 1900)
        ),
        SensorSample(
            0.9, Phase.DECODE, make_reading(200.0, 80.0, 4000, (), 1700)
        ),
    )


def test_each_sensor_response_uses_its_own_statistic() -> None:
    """
    Specify peak, maximum and mean of the decode readings.

    :returns: None when a pass means the peak memory is the biggest, the
        free memory is at that peak, the temperature is the highest, the
        clock is the mean and the throttle share is zero.
    :rtype: None
    """
    names = (
        "vram_used_mb",
        "vram_free_mb",
        "gpu_temp_c",
        "gpu_clock_mhz",
        "throttle_share",
    )
    values = dict(summarize([fake_measure(decode_samples())], names))
    assert values == {
        "vram_used_mb": 5000.0,
        "vram_free_mb": 3192.0,
        "gpu_temp_c": 80.0,
        "gpu_clock_mhz": 1700.0,
        "throttle_share": 0.0,
    }


def test_mean_power_uses_the_decode_readings_that_have_one() -> None:
    """
    Specify the power statistic.

    :returns: None when a pass means 100 W and 200 W give 150 W, the
        reading without power and the prefill one do not count.
    :rtype: None
    """
    values = dict(summarize([fake_measure(decode_samples())], ("power_w",)))
    assert values == {"power_w": 150.0}


def test_prefill_only_samples_give_no_sensor_response() -> None:
    """
    Specify that prefill readings never fill a response.

    :returns: None when a pass means nothing is reported.
    :rtype: None
    """
    prefill = SensorSample(0.0, Phase.PREFILL, make_reading())
    names = ("power_w", "energy_j_per_token", "vram_used_mb", "gpu_temp_c")
    assert summarize([fake_measure((prefill,))], names) == ()


@pytest.mark.parametrize(
    ("first", "tokens"),
    [(None, 100), (0.2, 0)],
    ids=["no-text", "no-tokens"],
)
def test_no_energy_without_a_first_text_or_tokens(
    first: float | None, tokens: int
) -> None:
    """
    Specify when a request has no energy value.

    :param float | None first: Seconds to the first text.
    :param int tokens: Completion tokens.
    :returns: None when a pass means power is reported and energy is not.
    :rtype: None
    """
    decode = sample(0.5, Phase.DECODE, power=100.0)
    measures = [fake_measure((decode,), first=first, tokens=tokens)]
    values = dict(summarize(measures, ("power_w", "energy_j_per_token")))
    assert values == {"power_w": 100.0}


def test_energy_of_one_token_is_reported() -> None:
    """
    Specify the smallest request that has an energy value.

    :returns: None when a pass means 100 W for 1.0 s over 1 token is
        100 J/token.
    :rtype: None
    """
    decode = sample(0.5, Phase.DECODE, power=100.0)
    measures = [fake_measure((decode,), tokens=1)]
    values = dict(summarize(measures, ("energy_j_per_token",)))
    assert abs(values["energy_j_per_token"] - 100.0) < 1e-9


def test_a_request_that_ended_before_its_first_text_has_zero_energy() -> None:
    """
    Specify that a negative decode time counts as zero.

    :returns: None when a pass means a wall time below the first-text time
        gives 0 J/token.
    :rtype: None
    """
    decode = sample(0.5, Phase.DECODE, power=100.0)
    measures = [fake_measure((decode,), first=0.5, wall=0.25)]
    values = dict(summarize(measures, ("energy_j_per_token",)))
    assert values["energy_j_per_token"] == 0.0


def test_the_period_is_counted_from_the_time_of_the_last_read() -> None:
    """
    Specify that a read is not taken a little early.

    :returns: None when a pass means chunks 0.495 s apart with a 0.5 s
        period are read at every second chunk, four reads of seven.
    :rtype: None
    """
    _, sensor = measure(every=0.5, step=0.495)
    assert sensor.reads == 4
