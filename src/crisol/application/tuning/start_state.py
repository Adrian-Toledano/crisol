"""Wait for the GPU to cool and record the state a run starts in.

The "foreign" use is the GPU memory in use before our scratch model loads
(the run unloads first and reads it, see `run_one.attempt`); the model's
own memory, in use when the cooldown is read, is not counted. A start is
DIRTY when that use is over the limit of the experiment or when the
cooldown did not finish before its timeout; a dirty run is kept in the
file and left out of the fit. When no sensor answers nothing can be
judged: the temperature and throttle are unknown, and the start is dirty
only if the foreign use read before the load is over the limit.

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
    foreign_mb: int | None,
) -> StartState:
    """
    Wait for the cooldown, then describe the GPU at the start of a run.

    :param GpuSensor sensor: Read for temperature, throttle and memory.
    :param Measurement measurement: Holds the cooldown temperature and
        timeout and the foreign-use limit.
    :param Clock clock: A monotonic clock in seconds.
    :param Sleep sleep: Waits that many seconds between reads.
    :param int | None foreign_mb: MiB in use before our model loaded, or
        None when it could not be read.
    :returns: The start state.
    :rtype: StartState
    """
    reading = cool_down(sensor, measurement, clock, sleep)
    limit = measurement.abort_if_foreign_gpu_mb_over
    over = foreign_mb is not None and foreign_mb > limit
    if reading is None:
        return StartState(None, None, foreign_mb, over)
    cooled = reading.temp_c <= measurement.cooldown_gpu_temp_c
    return StartState(
        gpu_temp_c=reading.temp_c,
        throttled=throttle_active(reading),
        foreign_gpu_mb=foreign_mb,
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
