"""What a contract test needs to know about one GpuSensor.

Each implementation describes itself with a `SensorHarness` and is listed in
`SENSOR_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pytest

from crisol.domain.ports import GpuSensor
from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.sensors.nvidia_smi_sensor import (
    SENSOR_QUERY,
    NvidiaSmiSensor,
)

RECORDED_ROW = "92.50, 61, 2100, 8001, 97, 41, 0x0000000000000004, 3000, 8188"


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


def build_nvidia_smi_recorded_harness() -> SensorHarness:
    """
    Describe NvidiaSmiSensor replaying one recorded row.

    :returns: A harness whose runner answers the exact planned query.
    :rtype: SensorHarness
    """

    def runner(command: Sequence[str], _timeout: float) -> str:
        if tuple(command) != SENSOR_QUERY:
            raise AssertionError(f"unexpected command: {command}")
        return RECORDED_ROW

    return SensorHarness(NvidiaSmiSensor(runner), True)


def build_nvidia_smi_missing_binary_harness() -> SensorHarness:
    """
    Describe NvidiaSmiSensor on a machine without nvidia-smi.

    :returns: A harness whose runner raises FileNotFoundError.
    :rtype: SensorHarness
    """

    def runner(command: Sequence[str], _timeout: float) -> str:
        raise FileNotFoundError(command[0])

    return SensorHarness(NvidiaSmiSensor(runner), False)


def build_nvidia_smi_real_harness() -> SensorHarness:
    """
    Describe NvidiaSmiSensor on the real tool (read-only, one call).

    Skips the test when `nvidia-smi` is not installed.

    :returns: A harness that expects a reading from the real GPU.
    :rtype: SensorHarness
    """
    if shutil.which("nvidia-smi") is None:
        pytest.skip("nvidia-smi is not installed")
    return SensorHarness(NvidiaSmiSensor(), True)


SENSOR_FACTORIES: list[SensorFactory] = [
    SensorFactory("fake", build_fake_harness),
    SensorFactory("fake-empty", build_fake_empty_harness),
    SensorFactory("nvidia-smi-recorded", build_nvidia_smi_recorded_harness),
    SensorFactory(
        "nvidia-smi-missing-binary", build_nvidia_smi_missing_binary_harness
    ),
    SensorFactory("nvidia-smi-real", build_nvidia_smi_real_harness, slow=True),
]
