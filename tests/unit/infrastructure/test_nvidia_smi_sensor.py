"""Unit tests for FakeGpuSensor's scripting.

The file is ordered tests only.
"""

from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor


def make_reading(power_w: float) -> GpuReading:
    """
    Build a reading that differs only by its power.

    :param float power_w: The power draw.
    :returns: A valid reading.
    :rtype: GpuReading
    """
    return GpuReading(power_w, 50.0, 2000, 8000, 90, 30, (), 100, 8000)


def test_reads_follow_the_script_then_repeat_the_last() -> None:
    """
    The samples come in order and the last one repeats when they run out.

    :returns: Nothing. Passes when the powers read 1, 2, 2.
    :rtype: None
    """
    sensor = FakeGpuSensor((make_reading(1.0), make_reading(2.0)))
    readings = [sensor.read() for _ in range(3)]
    powers = [reading.power_w for reading in readings if reading]
    assert powers == [1.0, 2.0, 2.0]


def test_an_empty_script_returns_none() -> None:
    """
    With no samples the sensor behaves like a machine without a GPU.

    :returns: Nothing. Passes when read() gives None.
    :rtype: None
    """
    assert FakeGpuSensor(()).read() is None


def test_a_none_sample_is_returned_as_a_failed_read() -> None:
    """
    A None in the script stands for one failed read.

    :returns: Nothing. Passes when the reads are reading, None, reading.
    :rtype: None
    """
    first = make_reading(1.0)
    sensor = FakeGpuSensor((first, None, first))
    assert [sensor.read(), sensor.read(), sensor.read()] == [
        first,
        None,
        first,
    ]


def test_reads_are_counted() -> None:
    """
    The fake counts its reads so a test can check the polling.

    :returns: Nothing. Passes when two reads give a count of 2.
    :rtype: None
    """
    sensor = FakeGpuSensor((make_reading(1.0),))
    sensor.read()
    sensor.read()
    assert sensor.reads == 2
