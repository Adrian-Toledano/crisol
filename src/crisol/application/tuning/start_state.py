"""Wait for the GPU to cool and record the state a run starts in.

`prepare_start` is called with no model of ours loaded (the run unloads
first), so every MiB the sensor shows in use belongs to other programs and
is the "foreign" use. A start is DIRTY when that use is over the limit of
the experiment or when the cooldown did not finish before its timeout; a
dirty run is kept in the file and left out of the fit. When no sensor
answers nothing can be judged: the state is all unknown and not dirty.

The file is ordered constants, then functions.
"""

from collections.abc import Callable

from crisol.application.tuning.measure import Clock, throttle_active
from crisol.domain.ports import GpuSensor
from crisol.domain.tuning import Measurement
from crisol.domain.tuning_runs import GpuReading, StartState

POLL_SECONDS = 2.0
Sleep = Callable[[float], None]


def prepare_start(
    sensor: GpuSensor,
    measurement: Measurement,
    clock: Clock,
    sleep: Sleep,
) -> StartState:
    """
    Wait for the cooldown, then describe the GPU at the start of a run.

    :param GpuSensor sensor: Read for temperature, throttle and memory.
    :param Measurement measurement: Holds the cooldown temperature and
        timeout and the foreign-use limit.
    :param Clock clock: A monotonic clock in seconds.
    :param Sleep sleep: Waits that many seconds between reads.
    :returns: The start state.
    :rtype: StartState
    """
    reading = cool_down(sensor, measurement, clock, sleep)
    if reading is None:
        return StartState(None, None, None, False)
    cooled = reading.temp_c <= measurement.cooldown_gpu_temp_c
    over = reading.mem_used_mb > measurement.abort_if_foreign_gpu_mb_over
    return StartState(
        gpu_temp_c=reading.temp_c,
        throttled=throttle_active(reading),
        foreign_gpu_mb=reading.mem_used_mb,
        dirty=over or not cooled,
    )


def cool_down(
    sensor: GpuSensor,
    measurement: Measurement,
    clock: Clock,
    sleep: Sleep,
) -> GpuReading | None:
    """
    Read until the GPU is under the target or the timeout passes.

    :param GpuSensor sensor: The sensor.
    :param Measurement measurement: The cooldown temperature and timeout.
    :param Clock clock: A monotonic clock in seconds.
    :param Sleep sleep: Waits between reads.
    :returns: The last reading, or None when the sensor gave none.
    :rtype: GpuReading | None
    """
    started = clock()
    reading = sensor.read()
    while reading is not None and is_hot(reading, measurement):
        if clock() - started >= measurement.cooldown_timeout_s:
            break
        sleep(POLL_SECONDS)
        reading = sensor.read()
    return reading


def is_hot(reading: GpuReading, measurement: Measurement) -> bool:
    """
    Tell whether the GPU is still above the cooldown temperature.

    :param GpuReading reading: The latest reading.
    :param Measurement measurement: Holds the target temperature.
    :returns: True when it is above the target.
    :rtype: bool
    """
    return reading.temp_c > measurement.cooldown_gpu_temp_c
