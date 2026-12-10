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

FIXTURES = Path(__file__).parent.parent / "fixtures"
RAM_MB = 31000


@dataclass(frozen=True, slots=True)
class HardwareHarness:
    """
    One implementation of `HardwareDetector`, ready for the contract tests.

    :ivar HardwareDetector detector: The detector under test.
    :ivar int gpu_count: How many GPUs it must report.
    """

    detector: HardwareDetector
    gpu_count: int


@dataclass(frozen=True, slots=True)
class HardwareFactory:
    """
    A named way to build a `HardwareHarness`.

    :ivar str name: Label shown in the test ids.
    :ivar Callable[[], HardwareHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real hardware.
    """

    name: str
    build: Callable[[], HardwareHarness]
    slow: bool = False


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
    Describe NvidiaSmiDetector replaying recorded CSV.

    :returns: A harness whose detector reads the recorded fixtures.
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

    def runner(command: Sequence[str]) -> str:
        raise FileNotFoundError(command[0])

    return HardwareHarness(NvidiaSmiDetector(runner, lambda: RAM_MB), 0)


def replay_runner(
    gpus_file: str, apps_file: str
) -> Callable[[Sequence[str]], str]:
    """
    Build a command runner that answers from recorded files.

    :param str gpus_file: Fixture answering `--query-gpu`.
    :param str apps_file: Fixture answering `--query-compute-apps`.
    :returns: A runner returning the recorded text for each query.
    :rtype: Callable[[Sequence[str]], str]
    """

    def runner(command: Sequence[str]) -> str:
        is_apps = any("query-compute-apps" in part for part in command)
        name = apps_file if is_apps else gpus_file
        return (FIXTURES / name).read_text()

    return runner


HARDWARE_FACTORIES: list[HardwareFactory] = [
    HardwareFactory("fake", build_fake_harness),
    HardwareFactory("fake-empty", build_fake_empty_harness),
    HardwareFactory("nvidia-smi-recorded", build_nvidia_smi_harness),
    HardwareFactory(
        "nvidia-smi-missing-binary", build_nvidia_smi_missing_binary_harness
    ),
]
