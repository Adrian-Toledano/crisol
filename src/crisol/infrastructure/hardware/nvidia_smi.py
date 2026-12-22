"""HardwareDetector that reads `nvidia-smi` CSV output (plan P3).

GPUs come from `--query-gpu`, compute processes from
`--query-compute-apps`, RAM from `/proc/meminfo`. Nothing here raises: a
failure of the GPU query means `gpus=()`, a failure to read RAM means 0
MiB. The compute-apps query is retried once; if it still fails the GPUs
are kept with `compute_known=False`. Both nvidia-smi calls share one 2
second budget.
"""

import csv
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from crisol.domain.hardware import GpuInfo, HardwareProfile

Runner = Callable[[Sequence[str], float], str]
Clock = Callable[[], float]

MEMINFO = Path("/proc/meminfo")
KIB_PER_MIB = 1024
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


class NvidiaSmiDetector:
    """
    A `HardwareDetector` backed by the `nvidia-smi` command line tool.
    """

    def __init__(
        self,
        runner: Runner | None = None,
        ram_total_mb: Callable[[], int] | None = None,
        clock: Clock | None = None,
        use_gpu: bool = True,
    ) -> None:
        """
        Build the detector.

        :param Runner | None runner: Runs a command with a timeout in
            seconds and returns its stdout. Defaults to a subprocess call.
        :param Callable[[], int] | None ram_total_mb: Returns total RAM in
            MiB. Defaults to `/proc/meminfo`.
        :param Clock | None clock: Returns seconds from a monotonic clock.
            Defaults to `time.monotonic`.
        :param bool use_gpu: False for the CPU backend: nvidia-smi is never
            run and the profile has no GPU (ADR-0039).
        :returns: Nothing.
        :rtype: None
        """
        self._run = runner or run_command
        self._ram_total_mb = ram_total_mb or meminfo_ram_total_mb
        self._clock = clock or time.monotonic
        self._use_gpu = use_gpu

    def detect(self) -> HardwareProfile:
        """
        Inspect the machine. Never raises.

        :returns: The GPUs found (empty if nvidia-smi is missing or fails,
            or when built with `use_gpu=False`) and the total RAM (0 if it
            cannot be read).
        :rtype: HardwareProfile
        """
        gpus = self._detect_gpus() if self._use_gpu else ()
        return HardwareProfile(gpus, self._read_ram())

    def _detect_gpus(self) -> tuple[GpuInfo, ...]:
        """
        Query GPUs and processes within one 2 second budget.

        Each call gets the time that is left, so both together never wait
        longer than the budget.

        :returns: The GPUs, possibly none.
        :rtype: tuple[GpuInfo, ...]
        """
        budget_seconds = 2.0
        deadline = self._clock() + budget_seconds
        try:
            gpu_rows = parse_rows(self._run(GPU_QUERY, self._left(deadline)))
            app_rows = self._query_apps(deadline)
            return build_gpus(gpu_rows, app_rows)
        except (OSError, subprocess.SubprocessError, ValueError):
            return ()

    def _query_apps(self, deadline: float) -> list[list[str]] | None:
        """
        Query the compute processes, retrying once.

        :param float deadline: The clock reading when the budget ends.
        :returns: The rows, or None when both attempts failed.
        :rtype: list[list[str]] | None
        """
        attempts = 2
        for _ in range(attempts):
            try:
                text = self._run(APPS_QUERY, self._left(deadline))
                return parse_rows(text)
            except (OSError, subprocess.SubprocessError):
                continue
        return None

    def _left(self, deadline: float) -> float:
        """
        Tell how much of the budget remains.

        :param float deadline: The clock reading when the budget ends.
        :returns: The seconds left.
        :rtype: float
        :raises TimeoutError: If none is left.
        """
        left = deadline - self._clock()
        if left <= 0:
            raise TimeoutError("nvidia-smi budget used up")
        return left

    def _read_ram(self) -> int:
        """
        Read total RAM, giving 0 if that fails.

        :returns: Total RAM in MiB, or 0 when it cannot be read.
        :rtype: int
        """
        try:
            return self._ram_total_mb()
        except Exception:  # any failure of the RAM read must not raise
            return 0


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
    gpu_rows: list[list[str]], app_rows: list[list[str]] | None
) -> tuple[GpuInfo, ...]:
    """
    Combine GPU rows with the compute processes of each GPU.

    :param list[list[str]] gpu_rows: index, name, uuid, total, used, driver.
    :param list[list[str]] | None app_rows: gpu uuid, pid, process name, or
        None when the query failed (processes are then unknown).
    :returns: One GpuInfo per GPU row.
    :rtype: tuple[GpuInfo, ...]
    :raises ValueError: If a number is malformed or a row has too few
        fields.
    """
    known = app_rows is not None
    processes = group_processes(app_rows or [])
    return tuple(gpu_from_row(row, processes, known) for row in gpu_rows)


def group_processes(app_rows: list[list[str]]) -> dict[str, tuple[str, ...]]:
    """
    Group compute processes by the uuid of their GPU.

    :param list[list[str]] app_rows: gpu uuid, pid, process name.
    :returns: For each uuid, its processes as `"<pid>:<name>"`.
    :rtype: dict[str, tuple[str, ...]]
    :raises ValueError: If a row has too few fields.
    """
    grouped: dict[str, list[str]] = {}
    for uuid, pid, name in (row[:3] for row in app_rows):
        grouped.setdefault(uuid, []).append(f"{pid}:{name}")
    return {uuid: tuple(items) for uuid, items in grouped.items()}


def gpu_from_row(
    row: list[str], processes: dict[str, tuple[str, ...]], known: bool = True
) -> GpuInfo:
    """
    Build one GpuInfo from a `--query-gpu` row.

    :param list[str] row: index, name, uuid, total, used, driver.
    :param dict[str, tuple[str, ...]] processes: Compute processes by GPU
        uuid.
    :param bool known: False when the processes could not be read.
    :returns: The GPU.
    :rtype: GpuInfo
    :raises ValueError: If a number is malformed or the row has too few
        fields.
    """
    index, name, uuid, total, used, driver = row[:6]
    return GpuInfo(
        index=int(index),
        name=name,
        vram_total_mb=int(total),
        vram_used_mb=int(used),
        driver=driver or None,
        compute_processes=processes.get(uuid, ()),
        compute_known=known,
    )


def run_command(command: Sequence[str], timeout: float) -> str:
    """
    Run a command and return its stdout.

    :param Sequence[str] command: The program and its arguments.
    :param float timeout: Seconds to wait before giving up.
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
        timeout=timeout,
    )
    return done.stdout


def meminfo_ram_total_mb(path: Path = MEMINFO) -> int:
    """
    Read total system RAM from the `MemTotal` line of a meminfo file.

    :param Path path: The meminfo file. Defaults to `/proc/meminfo`.
    :returns: Total RAM in MiB, or 0 when the file is missing or has no
        readable `MemTotal` line (a non-Linux system).
    :rtype: int
    """
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return 0
    for line in lines:
        fields = line.split()
        if fields[:1] == ["MemTotal:"] and len(fields) >= 2:
            return total_mb(fields[1])
    return 0


def total_mb(kib_text: str) -> int:
    """
    Convert a kB count from meminfo to whole MiB.

    :param str kib_text: The number, such as `"16384"`.
    :returns: MiB, floored; 0 when the text is not ASCII digits.
    :rtype: int
    """
    if not (kib_text.isascii() and kib_text.isdigit()):
        return 0
    return int(kib_text) // KIB_PER_MIB
