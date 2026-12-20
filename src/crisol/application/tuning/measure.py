"""Measure one streamed request with the GPU sensor read between chunks.

`measure_request` streams one request and, whenever `sample_every_s` has
passed, reads the sensor in the same thread (no thread is added). A sample
is tagged PREFILL until the first text arrives and DECODE after it.
`summarize` turns the requests of one run into the response values the
experiment asked for. A value that cannot be known is left out, never
filled with a zero.

Power: the real sensor reads an unavailable `power.draw` as 0 (spike S1
to S4: `[N/A]` on the owner's GPU). A running GPU never draws 0 W, so when
every sample says 0 the power is "unavailable": `power_w` and
`energy_j_per_token` are left out of the run.

The file is ordered constants, classes, then functions.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from statistics import fmean, median

from crisol.application.tuning.energy import energy_per_token
from crisol.domain.chat import ChatChunk, ChatRequest, Timings
from crisol.domain.ports import GpuSensor, LLMProvider
from crisol.domain.tuning_runs import GpuReading, Phase, SensorSample

IDLE_REASON = "gpu_idle"
Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class RequestMeasure:
    """
    What one streamed request gave.

    :ivar Timings timings: The speeds the server reported, or empty ones.
    :ivar str server_build: The server fingerprint, empty when unknown.
    :ivar float wall_s: Seconds from sending to the last chunk.
    :ivar float | None first_text_s: Seconds to the first chunk with text
        (reply or thinking), or None when no chunk had text.
    :ivar int completion_tokens: Tokens the server counted, zero when it
        did not say.
    :ivar tuple[SensorSample, ...] samples: The sensor readings taken
        while it streamed, in time order; empty when no sensor answered.
    """

    timings: Timings
    server_build: str
    wall_s: float
    first_text_s: float | None
    completion_tokens: int
    samples: tuple[SensorSample, ...]


@dataclass(slots=True)
class Tracker:
    """
    The state of one stream while it is read.

    :ivar float started: The clock value when the request was sent.
    :ivar float last_read: The clock value of the last sensor read, or
        minus infinity before the first one.
    :ivar float | None first_text_s: Seconds to the first text, or None.
    :ivar list[SensorSample] samples: The readings so far.
    :ivar ChatChunk | None last: The last chunk seen.
    """

    started: float
    last_read: float = float("-inf")
    first_text_s: float | None = None
    samples: list[SensorSample] = field(default_factory=list)
    last: ChatChunk | None = None


def measure_request(
    provider: LLMProvider,
    sensor: GpuSensor,
    request: ChatRequest,
    sample_every_s: float,
    clock: Clock = time.monotonic,
) -> RequestMeasure:
    """
    Stream one request and read the sensor between its chunks.

    :param LLMProvider provider: Where the request is sent.
    :param GpuSensor sensor: Read at most once per `sample_every_s`.
    :param ChatRequest request: The request.
    :param float sample_every_s: Seconds between sensor reads, above 0.
    :param Clock clock: A monotonic clock in seconds, for tests.
    :returns: The measure.
    :rtype: RequestMeasure
    :raises ProviderError: If the request fails.
    """
    tracker = Tracker(started=clock())
    for chunk in provider.stream_chat(request):
        note_chunk(tracker, chunk, clock())
        read_if_due(tracker, sensor, sample_every_s, clock())
    return finish(tracker, clock())


def note_chunk(tracker: Tracker, chunk: ChatChunk, now: float) -> None:
    """
    Record the chunk: the last one and the first time text arrived.

    :param Tracker tracker: The stream state.
    :param ChatChunk chunk: The chunk just received.
    :param float now: The clock value.
    :returns: Nothing.
    :rtype: None
    """
    tracker.last = chunk
    has_text = bool(chunk.delta or chunk.reasoning)
    if has_text and tracker.first_text_s is None:
        tracker.first_text_s = now - tracker.started


def read_if_due(
    tracker: Tracker, sensor: GpuSensor, every_s: float, now: float
) -> None:
    """
    Read the sensor when `every_s` has passed since the last read.

    A read that returns None adds no sample.

    :param Tracker tracker: The stream state.
    :param GpuSensor sensor: The sensor.
    :param float every_s: The sample period.
    :param float now: The clock value.
    :returns: Nothing.
    :rtype: None
    """
    if now - tracker.last_read < every_s:
        return
    tracker.last_read = now
    reading = sensor.read()
    if reading is None:
        return
    phase = Phase.PREFILL if tracker.first_text_s is None else Phase.DECODE
    tracker.samples.append(SensorSample(now - tracker.started, phase, reading))


def finish(tracker: Tracker, now: float) -> RequestMeasure:
    """
    Build the measure once the stream has ended.

    :param Tracker tracker: The stream state.
    :param float now: The clock value.
    :returns: The measure.
    :rtype: RequestMeasure
    """
    last = tracker.last
    timings = (
        last.timings if last and last.timings else Timings(None, None, None)
    )
    usage = last.usage if last else None
    return RequestMeasure(
        timings=timings,
        server_build=last.server_fingerprint if last else "",
        wall_s=now - tracker.started,
        first_text_s=tracker.first_text_s,
        completion_tokens=usage.completion_tokens if usage else 0,
        samples=tuple(tracker.samples),
    )


def power_available(samples: Sequence[SensorSample]) -> bool:
    """
    Tell whether the sensor reported a power draw.

    :param Sequence[SensorSample] samples: Readings of the run.
    :returns: True when at least one reading has a power above 0.
    :rtype: bool
    """
    return any(sample.reading.power_w > 0 for sample in samples)


def summarize(
    measures: Sequence[RequestMeasure], names: Sequence[str]
) -> tuple[tuple[str, float], ...]:
    """
    Turn the measured requests of a run into the requested responses.

    Handles the `request`, `sensor` and `derived` sources of the catalog;
    the computed ones belong to the run. A name that cannot be known (no
    timings, no sample, no power) is left out, and an unknown name is
    ignored.

    :param Sequence[RequestMeasure] measures: The measured requests (the
        warmup is not among them).
    :param Sequence[str] names: The response names wanted, in order.
    :returns: (name, value) pairs for the ones that are known.
    :rtype: tuple[tuple[str, float], ...]
    """
    table = response_values(measures)
    pairs = ((name, table.get(name)) for name in names)
    return tuple((name, value) for name, value in pairs if value is not None)


def response_values(
    measures: Sequence[RequestMeasure],
) -> dict[str, float | None]:
    """
    Compute every response this module knows, None when unknown.

    :param Sequence[RequestMeasure] measures: The measured requests.
    :returns: The value of each response by name.
    :rtype: dict[str, float | None]
    """
    samples = [s for m in measures for s in m.samples]
    decode = [s.reading for s in samples if s.phase is Phase.DECODE]
    values = request_values(measures)
    values.update(sensor_values(decode))
    values.update(power_values(measures, samples, decode))
    return values


def request_values(
    measures: Sequence[RequestMeasure],
) -> dict[str, float | None]:
    """
    Compute the responses the request itself reports.

    :param Sequence[RequestMeasure] measures: The measured requests.
    :returns: The medians of generation speed, prompt speed and time to
        first text; None for one that no request reported.
    :rtype: dict[str, float | None]
    """
    return {
        "gen_tps": median_of([m.timings.gen_tps for m in measures]),
        "prompt_tps": median_of([m.timings.prompt_tps for m in measures]),
        "ttft_s": median_of([m.first_text_s for m in measures]),
    }


def sensor_values(
    decode: Sequence[GpuReading],
) -> dict[str, float | None]:
    """
    Compute the responses of the decode-phase sensor readings.

    :param Sequence[GpuReading] decode: The decode readings of the run.
    :returns: Peak VRAM, free VRAM at that peak, peak temperature, mean
        clock and throttle share; all None without a reading.
    :rtype: dict[str, float | None]
    """
    if not decode:
        return {}
    peak = max(decode, key=lambda reading: reading.mem_used_mb)
    throttled = [r for r in decode if throttle_active(r)]
    return {
        "vram_used_mb": float(peak.mem_used_mb),
        "vram_free_mb": float(peak.mem_total_mb - peak.mem_used_mb),
        "gpu_temp_c": max(r.temp_c for r in decode),
        "gpu_clock_mhz": fmean(r.sm_clock_mhz for r in decode),
        "throttle_share": len(throttled) / len(decode),
    }


def throttle_active(reading: GpuReading) -> bool:
    """
    Tell whether a reading has a throttle reason that matters.

    :param GpuReading reading: The reading.
    :returns: True when a reason other than an idle GPU is active.
    :rtype: bool
    """
    return any(reason != IDLE_REASON for reason in reading.throttle_reasons)


def power_values(
    measures: Sequence[RequestMeasure],
    samples: Sequence[SensorSample],
    decode: Sequence[GpuReading],
) -> dict[str, float | None]:
    """
    Compute power and energy, or nothing when power is unavailable.

    :param Sequence[RequestMeasure] measures: The measured requests.
    :param Sequence[SensorSample] samples: Every sample of the run.
    :param Sequence[GpuReading] decode: The decode readings.
    :returns: Mean decode power and the median energy per token; an empty
        dict when the sensor reported no power.
    :rtype: dict[str, float | None]
    """
    if not decode or not power_available(samples):
        return {}
    return {
        "power_w": fmean(r.power_w for r in decode),
        "energy_j_per_token": median_of([request_energy(m) for m in measures]),
    }


def request_energy(measure: RequestMeasure) -> float | None:
    """
    Compute the joules per token of one request.

    :param RequestMeasure measure: The request.
    :returns: J/token, or None without decode samples, tokens or a first
        text.
    :rtype: float | None
    """
    if measure.first_text_s is None or measure.completion_tokens < 1:
        return None
    decode_time = max(measure.wall_s - measure.first_text_s, 0.0)
    return energy_per_token(
        measure.samples, decode_time, measure.completion_tokens
    )


def median_of(values: Sequence[float | None]) -> float | None:
    """
    Take the median of the known values.

    :param Sequence[float | None] values: Numbers, some unknown.
    :returns: The median, or None when none is known.
    :rtype: float | None
    """
    known = [value for value in values if value is not None]
    return median(known) if known else None
