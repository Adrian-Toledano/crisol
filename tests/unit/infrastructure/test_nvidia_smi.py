"""Unit tests for NvidiaSmiDetector parsing and failure handling.

The file is ordered functions, then tests.
"""

import subprocess
from collections.abc import Callable, Sequence

from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from tests.contracts.hardware_harness import RAM_MB, replay_runner


def failing_runner(error: Exception) -> Callable[[Sequence[str]], str]:
    """
    Build a runner that always raises.

    :param Exception error: What to raise.
    :returns: A runner raising `error`.
    :rtype: Callable[[Sequence[str]], str]
    """

    def runner(_command: Sequence[str]) -> str:
        raise error

    return runner


def test_reads_gpu_fields_and_compute_processes() -> None:
    """
    The recorded CSV becomes one GpuInfo with its processes.

    :returns: Nothing. Passes when every field matches the fixture.
    :rtype: None
    """
    runner = replay_runner("nvidia_smi_gpus.csv", "nvidia_smi_apps.csv")
    profile = NvidiaSmiDetector(runner, lambda: RAM_MB).detect()
    gpu = profile.gpus[0]
    assert profile.ram_total_mb == RAM_MB
    assert (gpu.index, gpu.name) == (0, "NVIDIA GeForce RTX 4060")
    assert (gpu.vram_total_mb, gpu.vram_used_mb) == (8188, 1203)
    assert gpu.driver == "555.42.06"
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


def test_failures_give_no_gpus_and_keep_the_ram() -> None:
    """
    A non-zero exit, a timeout or garbage output all give gpus=().

    :returns: Nothing. Passes when each failure yields an empty tuple.
    :rtype: None
    """
    failures = (
        subprocess.CalledProcessError(9, "nvidia-smi"),
        subprocess.TimeoutExpired("nvidia-smi", 2),
        PermissionError("denied"),
    )
    for error in failures:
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

    def runner(_command: Sequence[str]) -> str:
        return "NVIDIA-SMI has failed because it couldn't communicate"

    assert NvidiaSmiDetector(runner, lambda: RAM_MB).detect().gpus == ()
