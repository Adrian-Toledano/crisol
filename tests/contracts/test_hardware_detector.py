"""Contract tests for the HardwareDetector port (plan section 3, Since 0.2).

Each test states one invariant from the port docstring and runs against every
implementation in `HARDWARE_FACTORIES`.

The file is ordered tests only.
"""

import pytest

from crisol.domain.hardware import HardwareProfile
from tests.contracts.hardware_harness import HardwareHarness

pytestmark = pytest.mark.contract


def test_detect_returns_a_profile_with_the_expected_gpu_count(
    hardware_harness: HardwareHarness,
) -> None:
    """
    detect() returns a HardwareProfile and never raises.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when the GPU count matches the harness.
    :rtype: None
    """
    profile = hardware_harness.detector.detect()
    assert isinstance(profile, HardwareProfile)
    assert len(profile.gpus) == hardware_harness.gpu_count


def test_gpus_are_a_tuple_with_distinct_indexes(
    hardware_harness: HardwareHarness,
) -> None:
    """
    gpus is an immutable tuple and no two GPUs share an index.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when the indexes are unique.
    :rtype: None
    """
    gpus = hardware_harness.detector.detect().gpus
    indexes = [gpu.index for gpu in gpus]
    assert isinstance(gpus, tuple)
    assert len(indexes) == len(set(indexes))


def test_vram_numbers_are_consistent(
    hardware_harness: HardwareHarness,
) -> None:
    """
    Each GPU has used VRAM between zero and its total.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when 0 <= used <= total for every GPU.
    :rtype: None
    """
    for gpu in hardware_harness.detector.detect().gpus:
        assert 0 <= gpu.vram_used_mb <= gpu.vram_total_mb


def test_detect_is_repeatable(hardware_harness: HardwareHarness) -> None:
    """
    Detection is read-only, so two calls give the same profile.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when both profiles are equal.
    :rtype: None
    """
    detector = hardware_harness.detector
    assert detector.detect() == detector.detect()


def test_unknown_compute_processes_are_never_listed(
    hardware_harness: HardwareHarness,
) -> None:
    """
    A GPU whose compute processes are unknown lists none of them.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when compute_known False implies an empty
        compute_processes.
    :rtype: None
    """
    for gpu in hardware_harness.detector.detect().gpus:
        assert gpu.compute_known or gpu.compute_processes == ()


def test_compute_known_matches_the_implementation(
    hardware_harness: HardwareHarness,
) -> None:
    """
    Each GPU reports compute_known as the harness says.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when the GPU is kept and compute_known is
        False exactly for the implementations whose compute query fails.
    :rtype: None
    """
    gpus = hardware_harness.detector.detect().gpus
    assert len(gpus) == hardware_harness.gpu_count
    for gpu in gpus:
        assert gpu.compute_known is hardware_harness.compute_known


def test_no_gpu_is_a_normal_result_with_system_ram(
    hardware_harness: HardwareHarness,
) -> None:
    """
    A profile with no GPU is a valid result that still reports RAM.

    :param HardwareHarness hardware_harness: The implementation under test.
    :returns: Nothing. Passes when a profile without GPUs has the RAM the
        harness provides (more than zero) and RAM is never negative.
    :rtype: None
    """
    profile = hardware_harness.detector.detect()
    assert profile.ram_total_mb >= 0
    if hardware_harness.gpu_count == 0:
        assert profile.gpus == ()
        assert profile.ram_total_mb > 0
