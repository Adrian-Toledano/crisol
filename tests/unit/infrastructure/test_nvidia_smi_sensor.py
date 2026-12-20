"""Unit tests for FakeGpuSensor and NvidiaSmiSensor.

The file is ordered constants, functions, then tests.
"""

import subprocess
from collections.abc import Sequence

import pytest

from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.sensors.nvidia_smi_sensor import (
    POWER_QUERY,
    SENSOR_QUERY,
    NvidiaSmiSensor,
    decode_throttle,
    parse_power_samples,
    reading_from_row,
)

SENSOR_COMMAND = SENSOR_QUERY
SMI_ROW = "92.50, 61, 2100, 8001, 97, 41, 0x0000000000000004, 3000, 8188"
POWER_REPORT = """
GPU 00000000:01:00.0
    GPU Power Readings
        Average Power Draw                             : N/A
        Instantaneous Power Draw                       : N/A
        Current Power Limit                            : 115.00 W
    Power Samples
        Duration                                       : 2.38 sec
        Number of Samples                              : 119
        Max                                            : 100.03 W
        Min                                            : 53.66 W
        Avg                                            : 91.56 W
    GPU Memory Power Readings
        Average Power Draw                             : N/A
"""
NA_ROW = "[N/A], 36, 345, 405, 70, 57, 0x0000000000000001, 698, 8188"


def make_reading(power_w: float | None) -> GpuReading:
    """
    Build a reading that differs only by its power.

    :param float | None power_w: The power draw, None when unknown.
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


def test_not_available_power_is_none_when_the_samples_are_missing() -> None:
    """
    A `[N/A]` power with no power samples reads as None, not zero.

    :returns: Nothing. Passes when power is None and temperature is kept.
    :rtype: None
    """
    sensor, _ = sensor_for(NA_ROW)
    reading = sensor.read()
    assert reading is not None
    assert (reading.power_w, reading.temp_c) == (None, 36.0)


def two_step_sensor(
    samples_text: str,
) -> tuple[NvidiaSmiSensor, list[tuple[str, ...]]]:
    """
    Build a sensor with the `[N/A]` row and a fixed power report.

    :param str samples_text: What `nvidia-smi -q -d POWER` prints.
    :returns: The sensor and the commands it ran.
    :rtype: tuple[NvidiaSmiSensor, list[tuple[str, ...]]]
    """
    calls: list[tuple[str, ...]] = []

    def runner(command: Sequence[str], _timeout: float) -> str:
        calls.append(tuple(command))
        return samples_text if tuple(command) == POWER_QUERY else NA_ROW

    return NvidiaSmiSensor(runner), calls


def test_not_available_power_comes_from_the_power_samples() -> None:
    """
    With `[N/A]` power the average of the power samples is the power.

    :returns: Nothing. Passes when power is the samples' Avg and the
        second command is the POWER query.
    :rtype: None
    """
    sensor, calls = two_step_sensor(POWER_REPORT)
    reading = sensor.read()
    assert reading is not None
    assert reading.power_w == 91.56
    assert calls == [SENSOR_COMMAND, POWER_QUERY]


def test_a_numeric_power_does_not_run_the_second_command() -> None:
    """
    A working `power.draw` is used as it is, with one call.

    :returns: Nothing. Passes when only the CSV query ran.
    :rtype: None
    """
    sensor, calls = sensor_for(SMI_ROW)
    sensor.read()
    assert calls == [SENSOR_COMMAND]


@pytest.mark.parametrize(
    "text",
    ["", "garbage", POWER_REPORT.replace("91.56 W", "N/A")],
    ids=["empty", "garbage", "avg-not-available"],
)
def test_a_power_report_without_a_usable_avg_gives_no_power(
    text: str,
) -> None:
    """
    An unreadable power report leaves the power None, the reading kept.

    :param str text: What the second command prints.
    :returns: Nothing. Passes when power is None and temperature is kept.
    :rtype: None
    """
    reading = two_step_sensor(text)[0].read()
    assert reading is not None
    assert (reading.power_w, reading.temp_c) == (None, 36.0)


def test_a_failing_power_report_leaves_the_power_none() -> None:
    """
    If the second command fails the reading is still returned.

    :returns: Nothing. Passes when power is None and temperature is kept.
    :rtype: None
    """

    def runner(command: Sequence[str], _timeout: float) -> str:
        if tuple(command) == POWER_QUERY:
            raise subprocess.TimeoutExpired("nvidia-smi", 1.0)
        return NA_ROW

    reading = NvidiaSmiSensor(runner).read()
    assert reading is not None
    assert (reading.power_w, reading.temp_c) == (None, 36.0)


def test_the_power_report_is_parsed_from_the_samples_block() -> None:
    """
    Only the Avg of the Power Samples block counts, not other Avg lines.

    :returns: Nothing. Passes when the Avg is 91.56 and a report with no
        block gives None.
    :rtype: None
    """
    assert parse_power_samples(POWER_REPORT) == 91.56
    assert parse_power_samples(POWER_REPORT.split("Power Samples")[0]) is None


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


def test_an_empty_script_still_counts_its_reads() -> None:
    """
    A fake with no samples counts the reads it answered with None.

    :returns: Nothing. Passes when two reads give a count of 2 and None.
    :rtype: None
    """
    sensor = FakeGpuSensor(())
    assert sensor.read() is None
    assert sensor.read() is None
    assert sensor.reads == 2


def test_the_query_asks_for_the_fields_in_the_order_they_are_read() -> None:
    """
    The query fields line up with the order the row is unpacked in.

    :returns: Nothing. Passes when the nine field names are in the
        expected order.
    :rtype: None
    """
    _, option = SENSOR_QUERY[0], SENSOR_QUERY[1]
    fields = option.partition("=")[2].split(",")
    assert fields == [
        "power.draw",
        "temperature.gpu",
        "clocks.sm",
        "clocks.mem",
        "utilization.gpu",
        "utilization.memory",
        "clocks_throttle_reasons.active",
        "memory.used",
        "memory.total",
    ]


def test_each_column_goes_to_its_own_reading_field() -> None:
    """
    A row of nine distinct values lands in the matching fields.

    :returns: Nothing. Passes when every field has its own column value.
    :rtype: None
    """
    row = "11.5, 22, 33, 44, 55, 66, 0x8, 77, 88"
    sensor, _ = sensor_for(row)
    assert sensor.read() == GpuReading(
        11.5, 22.0, 33, 44, 55, 66, ("hw_slowdown",), 77, 88
    )


def test_a_row_with_eight_fields_gives_none() -> None:
    """
    One field short is not a reading; one extra is ignored.

    :returns: Nothing. Passes when eight fields give None and ten give the
        reading of the first nine.
    :rtype: None
    """
    eight = "11.5, 22, 33, 44, 55, 66, 0x0, 77"
    ten = "11.5, 22, 33, 44, 55, 66, 0x0, 77, 88, 99"
    assert sensor_for(eight)[0].read() is None
    reading = sensor_for(ten)[0].read()
    assert reading is not None
    assert reading.mem_total_mb == 88


@pytest.mark.parametrize(
    ("bit", "name"),
    [
        (0x1, "gpu_idle"),
        (0x2, "applications_clocks_setting"),
        (0x4, "sw_power_cap"),
        (0x8, "hw_slowdown"),
        (0x10, "sync_boost"),
        (0x20, "sw_thermal_slowdown"),
        (0x40, "hw_thermal_slowdown"),
        (0x80, "hw_power_brake_slowdown"),
        (0x100, "display_clocks_setting"),
    ],
)
def test_each_throttle_bit_has_its_name(bit: int, name: str) -> None:
    """
    Every named bit decodes alone to its own name.

    :param int bit: The bit.
    :param str name: Its expected name.
    :returns: Nothing. Passes when the single bit gives that single name.
    :rtype: None
    """
    assert decode_throttle(f"0x{bit:016x}") == (name,)


def test_a_short_row_is_refused_with_its_reason() -> None:
    """
    The parser says why it refused the row.

    :returns: Nothing. Passes when the message is exactly "too few fields".
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^too few fields$"):
        reading_from_row(["1", "2", "3"])
