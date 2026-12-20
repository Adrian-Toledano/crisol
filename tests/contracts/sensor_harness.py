"""What a contract test needs to know about one GpuSensor.

Each implementation describes itself with a `SensorHarness` and is listed in
`SENSOR_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.ports import GpuSensor
from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor


@dataclass(frozen=True, slots=True)
class SensorHarness:
    """
    One implementation of `GpuSensor`, ready for the contract tests.

    :ivar GpuSensor sensor: The sensor under test.
    :ivar bool expects_reading: True when it must return a reading, False
        when it must return None (no GPU answers).
    """

    sensor: GpuSensor
    expects_reading: bool


@dataclass(frozen=True, slots=True)
class SensorFactory:
    """
    A named way to build a `SensorHarness`.

    :ivar str name: Label shown in the test ids.
    :ivar Callable[[], SensorHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real hardware.
    """

    name: str
    build: Callable[[], SensorHarness]
    slow: bool = False


def build_fake_harness() -> SensorHarness:
    """
    Describe FakeGpuSensor with a scripted reading.

    :returns: A harness whose fake returns one reading.
    :rtype: SensorHarness
    """
    reading = GpuReading(90.5, 61.0, 2100, 8000, 95, 40, (), 3000, 8188)
    return SensorHarness(FakeGpuSensor((reading,)), True)


def build_fake_empty_harness() -> SensorHarness:
    """
    Describe FakeGpuSensor on a machine where no GPU answers.

    :returns: A harness whose fake returns None.
    :rtype: SensorHarness
    """
    return SensorHarness(FakeGpuSensor(()), False)


SENSOR_FACTORIES: list[SensorFactory] = [
    SensorFactory("fake", build_fake_harness),
    SensorFactory("fake-empty", build_fake_empty_harness),
]
