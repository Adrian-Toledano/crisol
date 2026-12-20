"""Tests for the cooldown wait and the start state.

The file is ordered constants, then tests.
"""

from dataclasses import replace

from crisol.application.tuning.start_state import prepare_start
from crisol.domain.tuning import Measurement
from crisol.domain.tuning_runs import GpuReading, StartState
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from tests.unit.application.tuning.runner_support import (
    FakeClock,
    make_reading,
)

RULES = Measurement(
    case="long",
    cooldown_gpu_temp_c=55.0,
    cooldown_timeout_s=10.0,
    abort_if_foreign_gpu_mb_over=300,
)


def start(
    readings: list[GpuReading | None],
    rules: Measurement = RULES,
    begin: float = 0.0,
    foreign: int | None = 0,
) -> tuple[StartState, FakeGpuSensor, FakeClock]:
    """
    Prepare a start with a scripted sensor and a fake clock.

    :param list[GpuReading | None] readings: What the sensor returns.
    :param Measurement rules: The measurement rules.
    :param float begin: The value the fake clock starts at.
    :param int | None foreign: The memory in use before our model loaded.
    :returns: The state, the sensor and the clock.
    :rtype: tuple[StartState, FakeGpuSensor, FakeClock]
    """
    clock = FakeClock(begin)
    sensor = FakeGpuSensor(readings)
    state = prepare_start(sensor, rules, clock, clock.sleep, foreign)
    return state, sensor, clock


def test_a_cool_idle_gpu_starts_clean_without_waiting() -> None:
    """
    Specify the normal start.

    :returns: None when a pass means one read, no wait, the state copies
        the reading and is not dirty.
    :rtype: None
    """
    state, sensor, clock = start([make_reading(temp=40.0, used=200)])
    assert sensor.reads == 1
    assert clock.now == 0.0
    assert (state.gpu_temp_c, state.foreign_gpu_mb) == (40.0, 0)
    assert state.dirty is False
    assert state.throttled is False


def test_waits_until_the_gpu_is_under_the_target() -> None:
    """
    Specify the cooldown wait.

    :returns: None when a pass means two hot reads then a cool one end the
        wait after two polls and the run is clean.
    :rtype: None
    """
    hot, cool = (
        make_reading(temp=70.0, used=100),
        make_reading(temp=50.0, used=100),
    )
    state, sensor, clock = start([hot, hot, cool])
    assert sensor.reads == 3
    assert clock.now == 4.0
    assert state.dirty is False


def test_an_unfinished_cooldown_marks_the_start_dirty() -> None:
    """
    Specify the timeout: the run goes on, but dirty.

    :returns: None when a pass means a GPU that stays hot gives up after
        the timeout and the state is dirty with the last temperature.
    :rtype: None
    """
    state, _, clock = start([make_reading(temp=70.0)])
    assert clock.now >= 10.0
    assert state.dirty is True
    assert state.gpu_temp_c == 70.0


def test_foreign_gpu_use_over_the_limit_is_dirty() -> None:
    """
    Specify the foreign-use rule.

    :returns: None when a pass means 301 MiB of foreign use is dirty and
        300 is not, whatever the total in use is.
    :rtype: None
    """
    cool: list[GpuReading | None] = [make_reading(temp=40.0, used=4000)]
    over, _, _ = start(cool, foreign=301)
    edge, _, _ = start(cool, foreign=300)
    assert over.dirty is True
    assert edge.dirty is False


def test_a_throttle_reason_is_noted_but_idle_is_not() -> None:
    """
    Specify the throttled flag.

    :returns: None when a pass means a power cap sets it and an idle GPU
        does not; neither makes the start dirty.
    :rtype: None
    """
    capped, _, _ = start(
        [make_reading(temp=40.0, used=100, reasons=("sw_power_cap",))]
    )
    idle, _, _ = start([make_reading(temp=40.0, reasons=("gpu_idle",))])
    assert capped.throttled is True
    assert idle.throttled is False
    assert capped.dirty is False


def test_no_sensor_gives_an_unknown_clean_state() -> None:
    """
    Specify the missing-sensor case.

    :returns: None when a pass means everything is unknown, nothing is
        waited for and the start is not dirty.
    :rtype: None
    """
    state, sensor, clock = start([None], foreign=None)
    assert (state.gpu_temp_c, state.throttled) == (None, None)
    assert state.foreign_gpu_mb is None
    assert state.dirty is False
    assert sensor.reads == 1
    assert clock.now == 0.0


def test_a_zero_timeout_does_not_wait() -> None:
    """
    Specify that a zero timeout skips the wait.

    :returns: None when a pass means one read, no sleep, dirty.
    :rtype: None
    """
    rules = replace(RULES, cooldown_timeout_s=0.0)
    state, sensor, clock = start([make_reading(temp=70.0)], rules)
    assert (sensor.reads, clock.now) == (1, 0.0)
    assert state.dirty is True


def test_a_hot_gpu_is_dirty_even_with_little_foreign_memory() -> None:
    """
    Specify that an unfinished cooldown alone makes the start dirty.

    :returns: None when a pass means a GPU still hot after the timeout is
        dirty although its foreign memory is under the limit.
    :rtype: None
    """
    state, _, _ = start([make_reading(temp=70.0, used=100)], foreign=100)
    assert state.foreign_gpu_mb == 100
    assert state.dirty is True


def test_a_temperature_at_the_target_is_cooled() -> None:
    """
    Specify the edge of the cooldown target.

    :returns: None when a pass means 55.0 with a 55.0 target is not hot:
        one read, no wait, clean.
    :rtype: None
    """
    state, sensor, clock = start([make_reading(temp=55.0, used=100)])
    assert (sensor.reads, clock.now) == (1, 0.0)
    assert state.dirty is False


def test_the_timeout_is_measured_from_the_first_read() -> None:
    """
    Specify the timeout against a clock that does not start at zero.

    :returns: None when a pass means a clock at 1000 still allows the wait
        for a GPU that cools after two polls.
    :rtype: None
    """
    hot = make_reading(temp=70.0, used=100)
    cool = make_reading(temp=50.0, used=100)
    state, sensor, clock = start([hot, hot, cool], begin=1000.0)
    assert sensor.reads == 3
    assert clock.now == 1004.0
    assert state.dirty is False


def test_the_wait_stops_at_the_timeout_with_a_bounded_sleep_count() -> None:
    """
    Specify that the wait stops when the elapsed time reaches the timeout.

    :returns: None when a pass means a 10 s timeout with 2 s polls sleeps
        five times and reads six times, ending at exactly 10 s.
    :rtype: None
    """
    state, sensor, clock = start([make_reading(temp=70.0, used=100)])
    assert clock.now == 10.0
    assert sensor.reads == 6
    assert state.dirty is True


def test_the_models_own_memory_is_not_foreign() -> None:
    """
    Specify that memory in use after the load does not count as foreign.

    :returns: None when a pass means 3600 MiB in use with 100 MiB held
        before the load is clean and records 100 as the foreign use.
    :rtype: None
    """
    state, _, _ = start([make_reading(temp=40.0, used=3600)], foreign=100)
    assert state.dirty is False
    assert state.foreign_gpu_mb == 100


def test_an_unknown_foreign_baseline_is_not_dirty() -> None:
    """
    Specify that an unread baseline cannot make a start dirty.

    :returns: None when a pass means a cool GPU with a baseline of None
        is clean and records the foreign use as unknown.
    :rtype: None
    """
    state, _, _ = start([make_reading(temp=40.0, used=8000)], foreign=None)
    assert state.dirty is False
    assert state.foreign_gpu_mb is None


def test_the_baseline_is_kept_when_the_cooldown_read_fails() -> None:
    """
    Specify that a valid baseline survives a sensor that stops answering.

    :returns: None when a pass means a 5000 MiB baseline over the 300 MiB
        limit with a second read of None is dirty and records 5000.
    :rtype: None
    """
    state, _, _ = start([None], foreign=5000)
    assert state.dirty is True
    assert state.foreign_gpu_mb == 5000
    assert (state.gpu_temp_c, state.throttled) == (None, None)
