"""Unit tests for NvidiaSmiDetector parsing and failure handling.

The file is ordered functions, then tests.
"""

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from crisol.domain.hardware import HardwareProfile
from crisol.infrastructure.hardware.nvidia_smi import (
    NvidiaSmiDetector,
    gpu_from_row,
    meminfo_ram_total_mb,
    parse_rows,
    run_command,
)
from tests.contracts.hardware_harness import (
    APPS_COMMAND,
    GPU_COMMAND,
    RAM_MB,
    replay_runner,
    text_runner,
)

GPU_ROW = "0, NVIDIA GeForce RTX 4060, GPU-aa, 8188, 1203, 555.42.06"


def failing_runner(
    error: Exception,
) -> Callable[[Sequence[str], float], str]:
    """
    Build a runner that always raises.

    :param Exception error: What to raise.
    :returns: A runner raising `error`.
    :rtype: Callable[[Sequence[str], float], str]
    """

    def runner(_command: Sequence[str], _timeout: float) -> str:
        raise error

    return runner


def detect_text(gpus_text: str, apps_text: str = "") -> HardwareProfile:
    """
    Detect from literal command output.

    :param str gpus_text: What the GPU query prints.
    :param str apps_text: What the compute-apps query prints.
    :returns: The profile.
    :rtype: HardwareProfile
    """
    runner = text_runner(gpus_text, apps_text)
    return NvidiaSmiDetector(runner, lambda: RAM_MB).detect()


def fixed_clock(*readings: float) -> Callable[[], float]:
    """
    Build a clock that returns the given readings in order.

    :param float readings: The values to return, one per call.
    :returns: The clock.
    :rtype: Callable[[], float]
    """
    values = iter(readings)
    return lambda: next(values)


def read_fixture_profile() -> HardwareProfile:
    """
    Detect from the fixture CSV.

    :returns: The profile the detector builds from the fixture files.
    :rtype: HardwareProfile
    """
    runner = replay_runner("nvidia_smi_gpus.csv", "nvidia_smi_apps.csv")
    return NvidiaSmiDetector(runner, lambda: RAM_MB).detect()


def test_reads_the_ram_and_gpu_identity() -> None:
    """
    The fixture CSV gives the RAM, the index and the name.

    :returns: Nothing. Passes when those three match the fixture.
    :rtype: None
    """
    profile = read_fixture_profile()
    gpu = profile.gpus[0]
    assert profile.ram_total_mb == RAM_MB
    assert (gpu.index, gpu.name) == (0, "NVIDIA GeForce RTX 4060")


def test_reads_the_vram_and_driver() -> None:
    """
    The fixture CSV gives the memory sizes and the driver.

    :returns: Nothing. Passes when they match the fixture.
    :rtype: None
    """
    gpu = read_fixture_profile().gpus[0]
    assert (gpu.vram_total_mb, gpu.vram_used_mb) == (8188, 1203)
    assert gpu.driver == "555.42.06"


def test_reads_the_compute_processes() -> None:
    """
    The fixture CSV gives the compute processes of the GPU.

    :returns: Nothing. Passes when both processes are listed in order.
    :rtype: None
    """
    gpu = read_fixture_profile().gpus[0]
    assert gpu.compute_processes == (
        "4242:/app/llama-server",
        "4300:/usr/bin/python3",
    )


def test_processes_are_attached_to_their_own_gpu() -> None:
    """
    With two GPUs, processes go only to the GPU whose uuid they name.

    :returns: Nothing. Passes when GPU 1 has no processes.
    :rtype: None
    """
    runner = replay_runner("nvidia_smi_two_gpus.csv", "nvidia_smi_apps.csv")
    gpus = NvidiaSmiDetector(runner, lambda: RAM_MB).detect().gpus
    assert len(gpus[0].compute_processes) == 2
    assert gpus[1].compute_processes == ()


def test_no_compute_processes_gives_an_empty_tuple() -> None:
    """
    An idle GPU (empty apps output) has no compute processes.

    :returns: Nothing. Passes when compute_processes is empty.
    :rtype: None
    """
    runner = replay_runner("nvidia_smi_gpus.csv", "nvidia_smi_no_apps.csv")
    gpu = NvidiaSmiDetector(runner, lambda: RAM_MB).detect().gpus[0]
    assert gpu.compute_processes == ()


@pytest.mark.parametrize(
    "error",
    [
        subprocess.CalledProcessError(9, "nvidia-smi"),
        subprocess.TimeoutExpired("nvidia-smi", 2),
        PermissionError("denied"),
        FileNotFoundError("nvidia-smi"),
    ],
    ids=["non-zero-exit", "timeout", "permission", "missing-binary"],
)
def test_a_failing_command_gives_no_gpus_and_keeps_the_ram(
    error: Exception,
) -> None:
    """
    Each kind of command failure gives gpus=() and the RAM size.

    :param Exception error: What the runner raises, from the table.
    :returns: Nothing. Passes when gpus is empty and the RAM is kept.
    :rtype: None
    """
    detector = NvidiaSmiDetector(failing_runner(error), lambda: RAM_MB)
    profile = detector.detect()
    assert profile.gpus == ()
    assert profile.ram_total_mb == RAM_MB


def test_garbage_output_gives_no_gpus() -> None:
    """
    Output that is not the documented CSV does not raise.

    :returns: Nothing. Passes when gpus is empty.
    :rtype: None
    """

    text = "NVIDIA-SMI has failed because it couldn't communicate"
    assert detect_text(text).gpus == ()


def test_it_sends_exactly_the_two_documented_queries() -> None:
    """
    The GPU query, then the apps query, with the documented fields.

    :returns: Nothing. Passes when the recorded argv equal the literals.
    :rtype: None
    """
    seen: list[tuple[str, ...]] = []

    def runner(command: Sequence[str], _timeout: float) -> str:
        seen.append(tuple(command))
        return ""

    NvidiaSmiDetector(runner, lambda: RAM_MB).detect()
    assert seen == [GPU_COMMAND, APPS_COMMAND]


def test_the_two_calls_share_one_two_second_budget() -> None:
    """
    The second call gets only the time the first one left.

    :returns: Nothing. Passes when the timeouts are 2.0 then 1.25.
    :rtype: None
    """
    timeouts: list[float] = []

    def runner(_command: Sequence[str], timeout: float) -> str:
        timeouts.append(timeout)
        return ""

    clock = fixed_clock(10.0, 10.0, 10.75)
    NvidiaSmiDetector(runner, lambda: RAM_MB, clock).detect()
    assert timeouts == [2.0, 1.25]


def test_no_second_call_once_the_budget_is_used_up() -> None:
    """
    When the first call used all the time, the GPUs are kept but their
    compute processes are unknown, and the apps query never runs.

    :returns: Nothing. Passes when one command ran and the GPU is unknown.
    :rtype: None
    """
    seen: list[tuple[str, ...]] = []

    def runner(command: Sequence[str], _timeout: float) -> str:
        seen.append(tuple(command))
        return GPU_ROW

    clock = fixed_clock(10.0, 10.0, 12.0, 12.0)
    profile = NvidiaSmiDetector(runner, lambda: RAM_MB, clock).detect()
    assert seen == [GPU_COMMAND]
    assert [gpu.compute_known for gpu in profile.gpus] == [False]


def flaky_apps_runner(
    failures: int,
) -> tuple[Callable[[Sequence[str], float], str], list[tuple[str, ...]]]:
    """
    Build a runner whose apps query fails a number of times, then works.

    :param int failures: How many apps queries fail before one succeeds.
    :returns: The runner and the list of commands it saw.
    :rtype: tuple[Callable[[Sequence[str], float], str], list[tuple[str, ...]]]
    """
    seen: list[tuple[str, ...]] = []
    left = [failures]

    def runner(command: Sequence[str], _timeout: float) -> str:
        seen.append(tuple(command))
        if tuple(command) == GPU_COMMAND:
            return GPU_ROW
        if left[0] > 0:
            left[0] -= 1
            raise subprocess.CalledProcessError(9, "nvidia-smi")
        return "GPU-aa, 4242, /app/llama-server"

    return runner, seen


def test_a_failed_apps_query_is_retried_once() -> None:
    """
    One failure of the apps query is retried.

    :returns: Nothing. Passes when the apps query ran twice.
    :rtype: None
    """
    runner, seen = flaky_apps_runner(1)
    NvidiaSmiDetector(runner, lambda: RAM_MB).detect()
    assert seen == [GPU_COMMAND, APPS_COMMAND, APPS_COMMAND]


def test_a_retried_apps_query_lists_the_known_processes() -> None:
    """
    After a successful retry the processes are known and listed.

    :returns: Nothing. Passes when the process is listed as known.
    :rtype: None
    """
    runner, _seen = flaky_apps_runner(1)
    gpu = NvidiaSmiDetector(runner, lambda: RAM_MB).detect().gpus[0]
    assert gpu.compute_known is True
    assert gpu.compute_processes == ("4242:/app/llama-server",)


def test_two_failed_apps_queries_stop_after_two_tries() -> None:
    """
    The apps query is tried exactly twice.

    :returns: Nothing. Passes when the apps query ran exactly twice.
    :rtype: None
    """
    runner, seen = flaky_apps_runner(5)
    NvidiaSmiDetector(runner, lambda: RAM_MB).detect()
    assert seen == [GPU_COMMAND, APPS_COMMAND, APPS_COMMAND]


def test_two_failed_apps_queries_leave_processes_unknown() -> None:
    """
    When the retry fails too, the GPU stays and processes are unknown.

    :returns: Nothing. Passes when the GPU is kept, unknown and lists no
        process.
    :rtype: None
    """
    runner, _seen = flaky_apps_runner(5)
    gpu = NvidiaSmiDetector(runner, lambda: RAM_MB).detect().gpus[0]
    assert gpu.compute_known is False
    assert gpu.compute_processes == ()
    assert gpu.vram_total_mb == 8188


def test_a_successful_apps_query_marks_processes_as_known() -> None:
    """
    The normal path reports known compute processes, even when none.

    :returns: Nothing. Passes when compute_known is True.
    :rtype: None
    """
    gpu = detect_text(GPU_ROW).gpus[0]
    assert gpu.compute_known is True


def test_a_ram_failure_gives_zero_and_keeps_the_gpus() -> None:
    """
    If the RAM read fails, RAM is 0 and detect() still returns the GPUs.

    :returns: Nothing. Passes when ram_total_mb is 0 and one GPU is found.
    :rtype: None
    """

    def broken() -> int:
        raise RuntimeError("ram read failed")

    runner = text_runner(GPU_ROW, "")
    profile = NvidiaSmiDetector(runner, broken).detect()
    assert profile.ram_total_mb == 0
    assert len(profile.gpus) == 1


def test_run_command_returns_stdout() -> None:
    """
    The command output comes back as text.

    :returns: Nothing. Passes when stdout is returned.
    :rtype: None
    """
    command = (sys.executable, "-c", "print('hi')")
    assert run_command(command, 10.0) == "hi\n"


def test_run_command_passes_its_timeout_to_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The timeout argument reaches subprocess.run unchanged.

    :param pytest.MonkeyPatch monkeypatch: Replaces subprocess.run.
    :returns: Nothing. Passes when the kwarg is exactly 1.5.
    :rtype: None
    """
    given: dict[str, object] = {}

    def fake_run(*_args: object, **kwargs: object) -> SimpleNamespace:
        given.update(kwargs)
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    run_command(("x",), 1.5)
    assert given["timeout"] == 1.5


def test_run_command_raises_on_a_non_zero_exit() -> None:
    """
    A failing command raises CalledProcessError instead of returning.

    :returns: Nothing. Passes when CalledProcessError is raised.
    :rtype: None
    """
    command = (sys.executable, "-c", "import sys; sys.exit(3)")
    with pytest.raises(subprocess.CalledProcessError):
        run_command(command, 10.0)


def test_run_command_raises_when_the_command_hangs() -> None:
    """
    A command that outlives the timeout raises TimeoutExpired.

    :returns: Nothing. Passes when TimeoutExpired is raised.
    :rtype: None
    """
    command = ("sleep", "30")
    with pytest.raises(subprocess.TimeoutExpired):
        run_command(command, 0.05)


def test_missing_binary_with_the_default_runner_gives_no_gpus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With an empty PATH the real runner cannot find nvidia-smi.

    :param pytest.MonkeyPatch monkeypatch: Empties PATH.
    :returns: Nothing. Passes when gpus is empty and the RAM is kept.
    :rtype: None
    """
    monkeypatch.setenv("PATH", "")
    profile = NvidiaSmiDetector(ram_total_mb=lambda: RAM_MB).detect()
    assert profile == HardwareProfile((), RAM_MB)


def test_meminfo_ram_is_whole_mebibytes(tmp_path: Path) -> None:
    """
    MemTotal in kB is divided by 1024 and floored to an int.

    :param Path tmp_path: Holds a fake meminfo file.
    :returns: Nothing. Passes when 8 GiB plus 5 kB is the int 8192.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    total_kb = 8 * 1024**2 + 5
    meminfo.write_text(
        f"MemTotal:       {total_kb} kB\nMemFree:        1 kB\n"
    )
    ram = meminfo_ram_total_mb(meminfo)
    assert ram == 8192
    assert type(ram) is int


def test_meminfo_ram_is_zero_when_the_file_is_missing(
    tmp_path: Path,
) -> None:
    """
    Without a meminfo file (a non-Linux system) RAM is 0, not an error.

    :param Path tmp_path: Holds the missing path.
    :returns: Nothing. Passes when the result is 0.
    :rtype: None
    """
    assert meminfo_ram_total_mb(tmp_path / "absent") == 0


def test_meminfo_ram_is_zero_without_a_memtotal_line(
    tmp_path: Path,
) -> None:
    """
    A file with no readable MemTotal line gives 0.

    :param Path tmp_path: Holds a fake meminfo file.
    :returns: Nothing. Passes when the result is 0.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemFree:        1 kB\nMemTotal: lots kB\n")
    assert meminfo_ram_total_mb(meminfo) == 0


@pytest.mark.parametrize(
    "line",
    ["MemTotal: \u00b2 kB\n", "MemTotal:\n"],
    ids=["non-ascii-digit", "no-value"],
)
def test_meminfo_ram_is_zero_for_an_unusable_value(
    tmp_path: Path, line: str
) -> None:
    """
    A MemTotal line with a non-ASCII digit or no value gives 0.

    :param Path tmp_path: Holds a fake meminfo file.
    :param str line: The MemTotal line to write.
    :returns: Nothing. Passes when the result is 0.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(line)
    assert meminfo_ram_total_mb(meminfo) == 0


@pytest.mark.parametrize(
    "gpus_text", ["0, name", "0, name, GPU-aa, 8188, 1203"], ids=["2", "5"]
)
def test_a_gpu_row_with_too_few_fields_gives_no_gpus(
    gpus_text: str,
) -> None:
    """
    A short GPU row is a parse failure, not a crash.

    :param str gpus_text: The short row, from the parametrize table.
    :returns: Nothing. Passes when gpus is empty.
    :rtype: None
    """
    assert detect_text(gpus_text).gpus == ()


def test_an_apps_row_with_too_few_fields_gives_no_gpus() -> None:
    """
    A short compute-apps row is a parse failure, not a crash.

    :returns: Nothing. Passes when gpus is empty.
    :rtype: None
    """
    assert detect_text(GPU_ROW, "GPU-aa, 42").gpus == ()


def test_a_malformed_number_gives_no_gpus() -> None:
    """
    "[N/A]" where a number is expected gives gpus=().

    :returns: Nothing. Passes when gpus is empty.
    :rtype: None
    """
    row = "0, NVIDIA GeForce RTX 4060, GPU-aa, [N/A], 1203, 555.42.06"
    assert detect_text(row).gpus == ()


def test_an_empty_driver_is_none() -> None:
    """
    A blank driver field becomes None.

    :returns: Nothing. Passes when driver is None.
    :rtype: None
    """
    row = "0, NVIDIA GeForce RTX 4060, GPU-aa, 8188, 1203, "
    assert detect_text(row).gpus[0].driver is None


def test_spaces_after_commas_are_not_part_of_the_values() -> None:
    """
    The name keeps its inner spaces but loses the one after the comma.

    :returns: Nothing. Passes when the name and the driver are exact.
    :rtype: None
    """
    gpu = detect_text(GPU_ROW).gpus[0]
    assert (gpu.name, gpu.driver) == ("NVIDIA GeForce RTX 4060", "555.42.06")


def test_blank_lines_are_ignored() -> None:
    """
    A blank line in the middle or at the end does not add or break a GPU.

    :returns: Nothing. Passes when two GPUs and their processes are read.
    :rtype: None
    """
    second = "1, Other GPU, GPU-bb, 4096, 0, 555.42.06"
    gpus_text = f"{GPU_ROW}\n\n{second}\n\n"
    apps_text = "GPU-bb, 7, /bin/x\n\n"
    gpus = detect_text(gpus_text, apps_text).gpus
    assert [g.index for g in gpus] == [0, 1]
    assert gpus[1].compute_processes == ("7:/bin/x",)


def test_spaces_around_every_field_are_stripped() -> None:
    """
    Leading and trailing spaces in a row are not part of any field.

    :returns: Nothing. Passes when parse_rows gives clean fields.
    :rtype: None
    """
    assert parse_rows("0 ,  name , uuid") == [["0", "name", "uuid"]]


def test_a_budget_of_half_a_second_still_runs_the_second_call() -> None:
    """
    Any time left, even under one second, is enough to call again.

    :returns: Nothing. Passes when the second timeout is 0.5.
    :rtype: None
    """
    timeouts: list[float] = []

    def runner(_command: Sequence[str], timeout: float) -> str:
        timeouts.append(timeout)
        return ""

    clock = fixed_clock(10.0, 10.0, 11.5)
    NvidiaSmiDetector(runner, lambda: RAM_MB, clock).detect()
    assert timeouts == [2.0, 0.5]


def test_an_apps_row_with_an_extra_field_is_accepted() -> None:
    """
    Extra trailing fields of a compute-apps row are ignored.

    :returns: Nothing. Passes when the process is still listed.
    :rtype: None
    """
    gpu = detect_text(GPU_ROW, "GPU-aa, 42, /bin/x, extra").gpus[0]
    assert gpu.compute_processes == ("42:/bin/x",)


def test_a_gpu_row_with_an_extra_field_is_accepted() -> None:
    """
    Extra trailing fields of a GPU row are ignored.

    :returns: Nothing. Passes when the GPU is still reported.
    :rtype: None
    """
    assert len(detect_text(GPU_ROW + ", extra").gpus) == 1


def test_gpu_from_row_defaults_to_known_processes() -> None:
    """
    Without the flag, a built GPU has known compute processes.

    :returns: Nothing. Passes when compute_known is True.
    :rtype: None
    """
    row = ["0", "name", "GPU-aa", "8188", "1203", "555.42.06"]
    assert gpu_from_row(row, {}).compute_known is True


def test_meminfo_ram_reads_a_two_field_line(tmp_path: Path) -> None:
    """
    A MemTotal line with a value and no unit is still read.

    :param Path tmp_path: Holds a fake meminfo file.
    :returns: Nothing. Passes when 16384 is read as 16 MiB.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 16384\n")
    assert meminfo_ram_total_mb(meminfo) == 16


def test_meminfo_ram_keeps_looking_after_a_bare_label(
    tmp_path: Path,
) -> None:
    """
    A bare `MemTotal:` line is skipped and a later valid line is used.

    :param Path tmp_path: Holds a fake meminfo file.
    :returns: Nothing. Passes when the later line gives 16 MiB.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:\nMemTotal: 16384 kB\n")
    assert meminfo_ram_total_mb(meminfo) == 16


@pytest.mark.parametrize(
    "line",
    ["XMemTotal: 16384 kB\n", "MemTotal 16384 kB\n"],
    ids=["prefixed-label", "no-colon"],
)
def test_meminfo_ram_ignores_lines_that_are_not_memtotal(
    tmp_path: Path, line: str
) -> None:
    """
    A line whose first field is not exactly `MemTotal:` is not matched.

    :param Path tmp_path: Holds a fake meminfo file.
    :param str line: The near-miss line to write.
    :returns: Nothing. Passes when the result is 0.
    :rtype: None
    """
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(line)
    assert meminfo_ram_total_mb(meminfo) == 0
