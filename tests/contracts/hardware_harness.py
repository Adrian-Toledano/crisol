"""What a contract test needs to know about one HardwareDetector.

Each implementation describes itself with a `HardwareHarness` and is listed in
`HARDWARE_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.ports import HardwareDetector
from crisol.infrastructure.fakes import FakeHardware
from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from tests.contracts.factory import Factory

FIXTURES = Path(__file__).parent.parent / "fixtures"
RAM_MB = 31000
GPU_COMMAND = (
    "nvidia-smi",
    "--query-gpu=index,name,uuid,memory.total,memory.used,driver_version",
    "--format=csv,noheader,nounits",
)
APPS_COMMAND = (
    "nvidia-smi",
    "--query-compute-apps=gpu_uuid,pid,process_name",
    "--format=csv,noheader,nounits",
)


@dataclass(frozen=True, slots=True)
class HardwareHarness:
    """
    One implementation of `HardwareDetector`, ready for the contract tests.

    :ivar HardwareDetector detector: The detector under test.
    :ivar int gpu_count: How many GPUs it must report.
    :ivar bool compute_known: What every reported GPU must say about its
        compute processes (False when that query fails).
    """

    detector: HardwareDetector
    gpu_count: int
    compute_known: bool = True


def build_fake_harness() -> HardwareHarness:
    """
    Describe FakeHardware with one GPU.

    :returns: A harness whose fake reports one GPU.
    :rtype: HardwareHarness
    """
    gpu = GpuInfo(0, "Fake GPU", 8192, 1024, "1.0", ("42:fake",))
    profile = HardwareProfile((gpu,), RAM_MB)
    return HardwareHarness(FakeHardware(profile), 1)


def build_fake_empty_harness() -> HardwareHarness:
    """
    Describe FakeHardware on a machine without GPUs.

    :returns: A harness whose fake reports no GPU.
    :rtype: HardwareHarness
    """
    return HardwareHarness(FakeHardware(HardwareProfile((), RAM_MB)), 0)


def build_nvidia_smi_harness() -> HardwareHarness:
    """
    Describe NvidiaSmiDetector replaying fixture CSV.

    :returns: A harness whose detector reads the fixture files.
    :rtype: HardwareHarness
    """
    runner = replay_runner("nvidia_smi_gpus.csv", "nvidia_smi_apps.csv")
    return HardwareHarness(NvidiaSmiDetector(runner, lambda: RAM_MB), 1)


def build_nvidia_smi_missing_binary_harness() -> HardwareHarness:
    """
    Describe NvidiaSmiDetector on a machine without nvidia-smi.

    :returns: A harness whose runner raises FileNotFoundError.
    :rtype: HardwareHarness
    """

    def runner(command: Sequence[str], _timeout: float) -> str:
        raise FileNotFoundError(command[0])

    return HardwareHarness(NvidiaSmiDetector(runner, lambda: RAM_MB), 0)


def build_fake_unknown_harness() -> HardwareHarness:
    """
    Describe FakeHardware with compute processes marked unknown.

    :returns: A harness whose fake reports one GPU with unknown processes.
    :rtype: HardwareHarness
    """
    gpu = GpuInfo(0, "Fake GPU", 8192, 1024, None, (), compute_known=False)
    profile = HardwareProfile((gpu,), RAM_MB)
    return HardwareHarness(FakeHardware(profile), 1, False)


def build_nvidia_smi_apps_failing_harness() -> HardwareHarness:
    """
    Describe NvidiaSmiDetector whose compute-apps query always fails.

    :returns: A harness that still reports the one GPU.
    :rtype: HardwareHarness
    """
    gpus_text = (FIXTURES / "nvidia_smi_gpus.csv").read_text()

    def runner(command: Sequence[str], _timeout: float) -> str:
        if tuple(command) == GPU_COMMAND:
            return gpus_text
        raise OSError("apps query failed")

    detector = NvidiaSmiDetector(runner, lambda: RAM_MB)
    return HardwareHarness(detector, 1, False)


def build_nvidia_smi_cpu_backend_harness() -> HardwareHarness:
    """
    Describe NvidiaSmiDetector for the CPU backend: no GPU is asked about.

    :returns: A harness whose runner fails the test if any command runs,
        and that reports no GPU.
    :rtype: HardwareHarness
    """

    def runner(command: Sequence[str], _timeout: float) -> str:
        raise AssertionError(f"the CPU backend ran: {tuple(command)}")

    detector = NvidiaSmiDetector(runner, lambda: RAM_MB, use_gpu=False)
    return HardwareHarness(detector, 0)


def replay_runner(
    gpus_file: str, apps_file: str
) -> Callable[[Sequence[str], float], str]:
    """
    Build a command runner that answers from fixture files.

    :param str gpus_file: Fixture answering the GPU query.
    :param str apps_file: Fixture answering the compute-apps query.
    :returns: A runner returning the fixture text for each query.
    :rtype: Callable[[Sequence[str], float], str]
    """
    return text_runner(
        (FIXTURES / gpus_file).read_text(),
        (FIXTURES / apps_file).read_text(),
    )


def text_runner(
    gpus_text: str, apps_text: str
) -> Callable[[Sequence[str], float], str]:
    """
    Build a runner that answers the two exact nvidia-smi commands.

    Any other command fails the test, so a changed query is noticed.

    :param str gpus_text: The answer to `GPU_COMMAND`.
    :param str apps_text: The answer to `APPS_COMMAND`.
    :returns: A runner that raises AssertionError for an unknown command.
    :rtype: Callable[[Sequence[str], float], str]
    """
    answers = {GPU_COMMAND: gpus_text, APPS_COMMAND: apps_text}

    def runner(command: Sequence[str], _timeout: float) -> str:
        key = tuple(command)
        if key not in answers:
            raise AssertionError(f"unexpected command: {key}")
        return answers[key]

    return runner


HARDWARE_FACTORIES: list[Factory[HardwareHarness]] = [
    Factory("fake", build_fake_harness),
    Factory("fake-empty", build_fake_empty_harness),
    Factory("fake-unknown", build_fake_unknown_harness),
    Factory("nvidia-smi-fixture", build_nvidia_smi_harness),
    Factory("nvidia-smi-apps-failing", build_nvidia_smi_apps_failing_harness),
    Factory(
        "nvidia-smi-missing-binary", build_nvidia_smi_missing_binary_harness
    ),
    Factory("nvidia-smi-cpu-backend", build_nvidia_smi_cpu_backend_harness),
]
