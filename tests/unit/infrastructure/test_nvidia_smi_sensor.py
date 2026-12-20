"""Unit tests for FakeGpuSensor and NvidiaSmiSensor.

The file is ordered constants, functions, then tests.
"""

import subprocess
from collections.abc import Sequence

import pytest

from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.sensors.nvidia_smi_sensor import (
    SENSOR_QUERY,
    NvidiaSmiSensor,
    decode_throttle,
)

SENSOR_COMMAND = SENSOR_QUERY
SMI_ROW = "92.50, 61, 2100, 8001, 97, 41, 0x0000000000000004, 3000, 8188"
NA_ROW = "[N/A], 36, 345, 405, 70, 57, 0x0000000000000001, 698, 8188"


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


def sensor_for(text: str) -> tuple[NvidiaSmiSensor, list[tuple[str, ...]]]:
    """
    Build a sensor whose runner answers `text` and records the commands.

    :param str text: The output the fake nvidia-smi prints.
    :returns: The sensor and the list of commands it ran.
    :rtype: tuple[NvidiaSmiSensor, list[tuple[str, ...]]]
    """
    calls: list[tuple[str, ...]] = []

    def runner(command: Sequence[str], _timeout: float) -> str:
        calls.append(tuple(command))
        return text

    return NvidiaSmiSensor(runner), calls


def failing_sensor(error: Exception) -> NvidiaSmiSensor:
    """
    Build a sensor whose runner always raises.

    :param Exception error: What to raise.
    :returns: The sensor.
    :rtype: NvidiaSmiSensor
    """

    def runner(_command: Sequence[str], _timeout: float) -> str:
        raise error

    return NvidiaSmiSensor(runner)


def test_one_read_runs_the_exact_query_once() -> None:
    """
    A read makes one nvidia-smi call with the planned query.

    :returns: Nothing. Passes when the single command equals SENSOR_QUERY.
    :rtype: None
    """
    sensor, calls = sensor_for(SMI_ROW)
    sensor.read()
    assert calls == [SENSOR_COMMAND]


def test_a_row_is_parsed_into_a_reading() -> None:
    """
    Every column lands in its own field.

    :returns: Nothing. Passes when the reading equals the expected one.
    :rtype: None
    """
    sensor, _ = sensor_for(SMI_ROW)
    expected = GpuReading(
        92.5, 61.0, 2100, 8001, 97, 41, ("sw_power_cap",), 3000, 8188
    )
    assert sensor.read() == expected


def test_not_available_fields_become_zero() -> None:
    """
    A `[N/A]` number reads as zero and the rest is kept.

    :returns: Nothing. Passes when power is 0 and temperature is kept.
    :rtype: None
    """
    sensor, _ = sensor_for(NA_ROW)
    reading = sensor.read()
    assert reading is not None
    assert (reading.power_w, reading.temp_c) == (0.0, 36.0)


def test_a_not_available_throttle_field_means_no_reasons() -> None:
    """
    A `[N/A]` throttle mask gives an empty tuple.

    :returns: Nothing. Passes when the reasons are empty.
    :rtype: None
    """
    sensor, _ = sensor_for(SMI_ROW.replace("0x0000000000000004", "[N/A]"))
    reading = sensor.read()
    assert reading is not None
    assert reading.throttle_reasons == ()


def test_throttle_mask_is_decoded_to_names() -> None:
    """
    Each set bit gives its name, lowest bit first; zero gives none.

    :returns: Nothing. Passes when the decoded names match.
    :rtype: None
    """
    assert decode_throttle("0x0") == ()
    assert decode_throttle("0x0000000000000001") == ("gpu_idle",)
    assert decode_throttle("0x0000000000000044") == (
        "sw_power_cap",
        "hw_thermal_slowdown",
    )


def test_an_unknown_bit_is_named_by_its_value() -> None:
    """
    A bit without a known name still shows, so nothing is hidden.

    :returns: Nothing. Passes when the unknown bit appears by value.
    :rtype: None
    """
    assert decode_throttle("0x0000000000010000") == ("unknown_0x10000",)


def test_only_the_first_gpu_is_described() -> None:
    """
    With two rows, the first row is the reading.

    :returns: Nothing. Passes when the power is the first row's.
    :rtype: None
    """
    second = SMI_ROW.replace("92.5", "10.0")
    sensor, _ = sensor_for(SMI_ROW + "\n" + second)
    reading = sensor.read()
    assert reading is not None
    assert reading.power_w == 92.5


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("nvidia-smi"),
        PermissionError("denied"),
        subprocess.CalledProcessError(9, "nvidia-smi"),
        subprocess.TimeoutExpired("nvidia-smi", 1.0),
    ],
    ids=["missing", "permission", "exit-code", "timeout"],
)
def test_a_failing_tool_gives_none(error: Exception) -> None:
    """
    A missing or failing nvidia-smi gives None, never an exception.

    :param Exception error: What the runner raises.
    :returns: Nothing. Passes when read() returns None.
    :rtype: None
    """
    assert failing_sensor(error).read() is None


@pytest.mark.parametrize(
    "text",
    ["", "garbage", "1, 2, 3", SMI_ROW.replace("3000", "9000")],
    ids=["empty", "garbage", "short", "used-above-total"],
)
def test_unusable_output_gives_none(text: str) -> None:
    """
    Output that cannot make a valid reading gives None.

    :param str text: What the fake nvidia-smi prints.
    :returns: Nothing. Passes when read() returns None.
    :rtype: None
    """
    sensor, _ = sensor_for(text)
    assert sensor.read() is None


def test_the_call_waits_less_than_one_second() -> None:
    """
    The runner gets a timeout under the 1 second the port allows.

    :returns: Nothing. Passes when the timeout is under 1 second.
    :rtype: None
    """
    seen: list[float] = []

    def runner(_command: Sequence[str], timeout: float) -> str:
        seen.append(timeout)
        return SMI_ROW

    NvidiaSmiSensor(runner).read()
    assert 0 < seen[0] < 1.0
