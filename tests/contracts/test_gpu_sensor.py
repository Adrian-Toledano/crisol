"""Contract tests for the GpuSensor port (plan Phase 7, Since 0.7).

Each test states one invariant from the port docstring and runs against every
implementation in `SENSOR_FACTORIES`.

The file is ordered fixtures, then tests.
"""

import time

import pytest

from crisol.domain.tuning_runs import GpuReading
from tests.contracts.sensor_harness import (
    SENSOR_FACTORIES,
    SensorFactory,
    SensorHarness,
)

pytestmark = pytest.mark.contract


def parametrize_factory(factory: SensorFactory) -> pytest.ParameterSet:
    """
    Turn a factory into a pytest parameter with a readable id and marks.

    :param SensorFactory factory: The implementation to run against.
    :returns: A parameter whose id is the factory name, marked `slow` when
        the factory needs real hardware.
    :rtype: pytest.ParameterSet
    """
    marks = [pytest.mark.slow] if factory.slow else []
    return pytest.param(factory, id=factory.name, marks=marks)


@pytest.fixture(
    params=[parametrize_factory(factory) for factory in SENSOR_FACTORIES]
)
def sensor_harness(request: pytest.FixtureRequest) -> SensorHarness:
    """
    A fresh harness for each implementation in SENSOR_FACTORIES.

    :param pytest.FixtureRequest request: Holds the factory in `param`.
    :returns: The harness built by that factory.
    :rtype: SensorHarness
    """
    factory: SensorFactory = request.param
    return factory.build()


def test_read_returns_a_reading_or_none(
    sensor_harness: SensorHarness,
) -> None:
    """
    read() never raises and returns a GpuReading or None.

    :param SensorHarness sensor_harness: The implementation under test.
    :returns: Nothing. Passes when the result matches what the harness
        expects.
    :rtype: None
    """
    reading = sensor_harness.sensor.read()
    if sensor_harness.expects_reading:
        assert isinstance(reading, GpuReading)
    else:
        assert reading is None


def test_numbers_are_zero_or_more_and_memory_fits(
    sensor_harness: SensorHarness,
) -> None:
    """
    Every number is zero or more and memory in use is at most the total.

    :param SensorHarness sensor_harness: The implementation under test.
    :returns: Nothing. Passes when the numbers are in range.
    :rtype: None
    """
    reading = sensor_harness.sensor.read()
    if reading is None:
        return
    assert reading.power_w is None or reading.power_w >= 0
    numbers = (
        reading.temp_c,
        reading.sm_clock_mhz,
        reading.mem_clock_mhz,
        reading.util_gpu_pct,
        reading.util_mem_pct,
        reading.mem_used_mb,
        reading.mem_total_mb,
    )
    assert all(number >= 0 for number in numbers)
    assert reading.mem_used_mb <= reading.mem_total_mb


def test_throttle_reasons_are_a_tuple_of_names(
    sensor_harness: SensorHarness,
) -> None:
    """
    The throttle reasons are an immutable tuple of non-empty strings.

    :param SensorHarness sensor_harness: The implementation under test.
    :returns: Nothing. Passes when the shape holds.
    :rtype: None
    """
    reading = sensor_harness.sensor.read()
    if reading is None:
        return
    assert isinstance(reading.throttle_reasons, tuple)
    assert all(name for name in reading.throttle_reasons)


def test_a_read_takes_under_one_second(
    sensor_harness: SensorHarness,
) -> None:
    """
    One read finishes in under 1 second.

    :param SensorHarness sensor_harness: The implementation under test.
    :returns: Nothing. Passes when the elapsed time is under 1 second.
    :rtype: None
    """
    started = time.monotonic()
    sensor_harness.sensor.read()
    assert time.monotonic() - started < 1.0
