"""GpuSensor that reads one `nvidia-smi` CSV row per call (plan Phase 7).

One call per read, first GPU only. Nothing here raises: a missing tool, a
failing driver or output that is not a valid reading all give `None`. A
field shown as `[N/A]` reads as zero, except the power.

Some GPUs show `power.draw` as `[N/A]` (spike S2b: the RTX 4060 laptop
GPU). Then a second call, `nvidia-smi -q -d POWER`, gives the `Avg` of its
"Power Samples" block, a 2.4 s moving mean that follows the load. If that
fails too, the power is None (unknown), never zero.
"""

import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import replace

from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.hardware.nvidia_smi import parse_rows, run_command

Runner = Callable[[Sequence[str], float], str]

SENSOR_QUERY = (
    "nvidia-smi",
    "--query-gpu=power.draw,temperature.gpu,clocks.sm,clocks.mem,"
    "utilization.gpu,utilization.memory,clocks_throttle_reasons.active,"
    "memory.used,memory.total",
    "--format=csv,noheader,nounits",
)
POWER_QUERY = ("nvidia-smi", "-q", "-d", "POWER", "-i", "0")
SAMPLES_AVG = re.compile(
    r"Power Samples\b.*?^\s*Avg\s*:\s*([0-9.]+)\s*W",
    re.DOTALL | re.MULTILINE,
)
FIELD_COUNT = 9
THROTTLE_COLUMN = 6
NOT_AVAILABLE = "[N/A]"
READ_TIMEOUT_SECONDS = 0.9
THROTTLE_NAMES = (
    (0x1, "gpu_idle"),
    (0x2, "applications_clocks_setting"),
    (0x4, "sw_power_cap"),
    (0x8, "hw_slowdown"),
    (0x10, "sync_boost"),
    (0x20, "sw_thermal_slowdown"),
    (0x40, "hw_thermal_slowdown"),
    (0x80, "hw_power_brake_slowdown"),
    (0x100, "display_clocks_setting"),
)


class NvidiaSmiSensor:
    """
    A `GpuSensor` backed by the `nvidia-smi` command line tool.
    """

    def __init__(self, runner: Runner | None = None) -> None:
        """
        Build the sensor.

        :param Runner | None runner: Runs a command with a timeout in
            seconds and returns its stdout. Defaults to a subprocess call.
        :returns: Nothing.
        :rtype: None
        """
        self._run = runner or run_command

    def read(self) -> GpuReading | None:
        """
        Read the first GPU with one nvidia-smi call. Never raises.

        :returns: The reading, or None when the tool is missing, fails or
            prints something that is not a valid reading.
        :rtype: GpuReading | None
        """
        try:
            text = self._run(SENSOR_QUERY, READ_TIMEOUT_SECONDS)
            reading = reading_from_row(parse_rows(text)[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return None
        if reading.power_w is not None:
            return reading
        return replace(reading, power_w=self._sampled_power())

    def _sampled_power(self) -> float | None:
        """
        Read the power from the "Power Samples" block. Never raises.

        :returns: The average in watts, or None when the call fails or
            the block is missing.
        :rtype: float | None
        """
        try:
            text = self._run(POWER_QUERY, READ_TIMEOUT_SECONDS)
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_power_samples(text)


def reading_from_row(row: list[str]) -> GpuReading:
    """
    Build a reading from one query row.

    :param list[str] row: The nine columns of `SENSOR_QUERY`.
    :returns: The reading.
    :rtype: GpuReading
    :raises ValueError: If the row is short, a number is malformed or the
        values break the reading's rules.
    """
    if len(row) < FIELD_COUNT:
        raise ValueError("too few fields")
    power, temp, sm, mem, util_gpu, util_mem, mask, used, total = row[
        :FIELD_COUNT
    ]
    return GpuReading(
        power_w=None if power == NOT_AVAILABLE else float(power),
        temp_c=number(temp),
        sm_clock_mhz=int(number(sm)),
        mem_clock_mhz=int(number(mem)),
        util_gpu_pct=int(number(util_gpu)),
        util_mem_pct=int(number(util_mem)),
        throttle_reasons=decode_throttle(mask),
        mem_used_mb=int(number(used)),
        mem_total_mb=int(number(total)),
    )


def parse_power_samples(text: str) -> float | None:
    """
    Find the `Avg` of the "Power Samples" block in `nvidia-smi -q` text.

    :param str text: The output of `nvidia-smi -q -d POWER`.
    :returns: The average in watts, or None when the block or its `Avg`
        is missing or not a number.
    :rtype: float | None
    """
    match = SAMPLES_AVG.search(text)
    return float(match.group(1)) if match else None


def number(text: str) -> float:
    """
    Parse one numeric field, reading `[N/A]` as zero.

    :param str text: The field.
    :returns: The value.
    :rtype: float
    :raises ValueError: If the text is not a number.
    """
    return 0.0 if text == NOT_AVAILABLE else float(text)


def decode_throttle(mask: str) -> tuple[str, ...]:
    """
    Turn the throttle reason bitmask into names, lowest bit first.

    :param str mask: A hex string such as `0x0000000000000044`, or `[N/A]`.
    :returns: The names of the set bits; a bit with no known name appears
        as `unknown_0x<bit>`; empty when no bit is set or the mask is
        `[N/A]`.
    :rtype: tuple[str, ...]
    :raises ValueError: If the text is not a hex number.
    """
    if mask == NOT_AVAILABLE:
        return ()
    value = int(mask, 16)
    names = [name for bit, name in THROTTLE_NAMES if value & bit]
    known = sum(bit for bit, _ in THROTTLE_NAMES)
    unknown = value & ~known
    unknown_bits = [
        f"unknown_{hex(1 << position)}"
        for position in range(unknown.bit_length())
        if unknown >> position & 1
    ]
    return tuple(names + unknown_bits)
