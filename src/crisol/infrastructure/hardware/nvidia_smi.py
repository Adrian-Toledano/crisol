"""HardwareDetector that reads `nvidia-smi` CSV output (plan P3).

GPUs come from `--query-gpu`, compute processes from
`--query-compute-apps`, RAM from psutil. Nothing here raises: any failure
means `gpus=()`.
"""

import csv
import subprocess
from collections.abc import Callable, Sequence

import psutil

from crisol.domain.hardware import GpuInfo, HardwareProfile

Runner = Callable[[Sequence[str]], str]

TIMEOUT_SECONDS = 1.0
CSV_FORMAT = "--format=csv,noheader,nounits"
GPU_QUERY = (
    "nvidia-smi",
    "--query-gpu=index,name,uuid,memory.total,memory.used,driver_version",
    CSV_FORMAT,
)
APPS_QUERY = (
    "nvidia-smi",
    "--query-compute-apps=gpu_uuid,pid,process_name",
    CSV_FORMAT,
)
BYTES_PER_MB = 1024 * 1024


class NvidiaSmiDetector:
    """
    A `HardwareDetector` backed by the `nvidia-smi` command line tool.
    """

    def __init__(
        self,
        runner: Runner | None = None,
        ram_total_mb: Callable[[], int] | None = None,
    ) -> None:
        """
        Build the detector.

        :param Runner | None runner: Runs a command and returns its stdout.
            Defaults to a subprocess call with a short timeout.
        :param Callable[[], int] | None ram_total_mb: Returns total RAM in
            MiB. Defaults to psutil.
        :returns: Nothing.
        :rtype: None
        """
        self._run = runner or run_command
        self._ram_total_mb = ram_total_mb or psutil_ram_total_mb

    def detect(self) -> HardwareProfile:
        """
        Inspect the machine. Never raises.

        :returns: The GPUs found (empty if nvidia-smi is missing or fails)
            and the total RAM.
        :rtype: HardwareProfile
        """
        return HardwareProfile(self._detect_gpus(), self._ram_total_mb())

    def _detect_gpus(self) -> tuple[GpuInfo, ...]:
        """
        Query GPUs and processes, giving no GPUs on any failure.

        :returns: The GPUs, possibly none.
        :rtype: tuple[GpuInfo, ...]
        """
        try:
            gpu_rows = parse_rows(self._run(GPU_QUERY))
            app_rows = parse_rows(self._run(APPS_QUERY))
            return build_gpus(gpu_rows, app_rows)
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return ()


def run_command(command: Sequence[str]) -> str:
    """
    Run a command and return its stdout.

    :param Sequence[str] command: The program and its arguments.
    :returns: The standard output.
    :rtype: str
    :raises OSError: If the program cannot be started.
    :raises subprocess.SubprocessError: On a non-zero exit or a timeout.
    """
    done = subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_SECONDS,
    )
    return done.stdout


def psutil_ram_total_mb() -> int:
    """
    Read total system RAM.

    :returns: Total RAM in MiB.
    :rtype: int
    """
    return psutil.virtual_memory().total // BYTES_PER_MB


def parse_rows(text: str) -> list[list[str]]:
    """
    Split nvidia-smi CSV output into stripped fields per non-empty line.

    :param str text: The output of a `--format=csv,noheader` query.
    :returns: One list of fields per line.
    :rtype: list[list[str]]
    """
    reader = csv.reader(text.splitlines(), skipinitialspace=True)
    return [[field.strip() for field in row] for row in reader if row]


def build_gpus(
    gpu_rows: list[list[str]], app_rows: list[list[str]]
) -> tuple[GpuInfo, ...]:
    """
    Combine GPU rows with the compute processes of each GPU.

    :param list[list[str]] gpu_rows: index, name, uuid, total, used, driver.
    :param list[list[str]] app_rows: gpu uuid, pid, process name.
    :returns: One GpuInfo per GPU row.
    :rtype: tuple[GpuInfo, ...]
    :raises ValueError: If a number is malformed.
    :raises IndexError: If a row has too few fields.
    """
    processes = group_processes(app_rows)
    return tuple(
        gpu_from_row(row, processes.get(row[2], ())) for row in gpu_rows
    )


def group_processes(app_rows: list[list[str]]) -> dict[str, tuple[str, ...]]:
    """
    Group compute processes by the uuid of their GPU.

    :param list[list[str]] app_rows: gpu uuid, pid, process name.
    :returns: For each uuid, its processes as `"<pid>:<name>"`.
    :rtype: dict[str, tuple[str, ...]]
    :raises IndexError: If a row has too few fields.
    """
    grouped: dict[str, list[str]] = {}
    for uuid, pid, name in (row[:3] for row in app_rows):
        grouped.setdefault(uuid, []).append(f"{pid}:{name}")
    return {uuid: tuple(items) for uuid, items in grouped.items()}


def gpu_from_row(row: list[str], processes: tuple[str, ...]) -> GpuInfo:
    """
    Build one GpuInfo from a `--query-gpu` row.

    :param list[str] row: index, name, uuid, total, used, driver.
    :param tuple[str, ...] processes: The GPU's compute processes.
    :returns: The GPU.
    :rtype: GpuInfo
    :raises ValueError: If a number is malformed.
    :raises IndexError: If the row has too few fields.
    """
    index, name, _uuid, total, used, driver = row[:6]
    return GpuInfo(
        index=int(index),
        name=name,
        vram_total_mb=int(total),
        vram_used_mb=int(used),
        driver=driver or None,
        compute_processes=processes,
    )
