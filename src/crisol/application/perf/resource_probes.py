"""Resource probes: memory of a child command and GPU memory.

Every reader is injected, so no unit test starts a process, reads a real
GPU or waits.
"""

import resource
from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.errors import ProviderError
from crisol.domain.hardware import GpuInfo
from crisol.domain.ports import HardwareDetector, ModelRuntime

KIB_PER_MIB = 1024
LOADED_HINT = "a model may be loaded: run `crisol runtime unload --all`"


@dataclass(frozen=True, slots=True)
class VramStages:
    """
    VRAM in use around one model load, in MiB.

    :ivar int | None before_load: Before the model loaded.
    :ivar int | None after_load: With the model loaded.
    :ivar int | None after_unload: After the model unloaded.
    """

    before_load: int | None
    after_load: int | None
    after_unload: int | None


def peak_child_rss_mb(
    run_child: Callable[[], object],
    read_children_peak_kb: Callable[[], int],
) -> float:
    """
    Run a child command, then read the peak resident memory of children.

    The kernel keeps the largest peak of all waited children, so run the
    child in a fresh process when the number must belong to it alone.

    :param Callable[[], object] run_child: Starts the child and waits for
        it to end.
    :param Callable[[], int] read_children_peak_kb: Returns the peak
        resident memory of waited children in KiB.
    :returns: The peak in MiB.
    :rtype: float
    """
    run_child()
    return read_children_peak_kb() / KIB_PER_MIB


def children_peak_kb() -> int:
    """
    Read the peak resident memory of waited children from the kernel.

    :returns: The peak in KiB (Linux reports `ru_maxrss` in KiB).
    :rtype: int
    """
    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss


def measure_vram_stages(
    detector: HardwareDetector,
    load: Callable[[], object],
    unload: Callable[[], object],
) -> VramStages:
    """
    Read VRAM before a load, after it and after the unload.

    The reads sit outside the load and unload calls, so a read (about
    20 ms) never counts in a timed region.

    :param HardwareDetector detector: Reads the GPU memory in use.
    :param Callable[[], object] load: Loads the model and waits.
    :param Callable[[], object] unload: Unloads the model and waits.
    :returns: The three readings; each is None when no GPU answers.
    :rtype: VramStages
    """
    before = vram_used_mb(detector)
    load()
    loaded = vram_used_mb(detector)
    unload()
    return VramStages(before, loaded, vram_used_mb(detector))


def vram_used_mb(detector: HardwareDetector) -> int | None:
    """
    Read the VRAM in use on the first GPU.

    :param HardwareDetector detector: Reads the GPU memory in use.
    :returns: MiB in use, or None when no GPU was found.
    :rtype: int | None
    """
    gpus = detector.detect().gpus
    if not gpus:
        return None
    return gpus[0].vram_used_mb


def foreign_gpu_blocker(
    detector: HardwareDetector,
    threshold_mb: int,
    settle_seconds: float,
    sleep: Callable[[float], object],
    runtime: ModelRuntime | None = None,
) -> str | None:
    """
    Say why a GPU probe must not start, or None when the GPU is free.

    Call it with `functools.partial` to get the `gpu_blocker` callable
    (`() -> str | None`). It waits `settle_seconds` first so memory just
    freed by a previous run is released before the read. With none of
    our models loaded, every MiB in use belongs to other programs; when
    the runtime reports a loaded model the reason says so, because the
    memory may be Crisol's own (nothing is unloaded here).

    :param HardwareDetector detector: Reads the GPU memory in use.
    :param int threshold_mb: The most foreign MiB allowed.
    :param float settle_seconds: How long to wait before reading.
    :param Callable[[float], object] sleep: Waits that many seconds.
    :param ModelRuntime | None runtime: The engine, asked only which
        models are loaded, or None to skip that question.
    :returns: The reason to refuse, or None when the GPU is free or no
        GPU answers.
    :rtype: str | None
    """
    sleep(settle_seconds)
    gpus = detector.detect().gpus
    if not gpus:
        return None
    gpu = gpus[0]
    if gpu.vram_used_mb <= threshold_mb:
        return None
    holders = holder_text(gpu)
    reason = (
        f"other programs hold {gpu.vram_used_mb} MiB of GPU memory "
        f"(limit {threshold_mb} MiB): {holders}"
    )
    if model_is_loaded(runtime):
        return f"{reason}; {LOADED_HINT}"
    return reason


def holder_text(gpu: GpuInfo) -> str:
    """
    Name what holds the GPU memory.

    :param GpuInfo gpu: The GPU.
    :returns: The compute processes, or why they are not listed.
    :rtype: str
    """
    if not gpu.compute_known:
        return "could not read the process list"
    return ", ".join(gpu.compute_processes) or "unknown programs"


def model_is_loaded(runtime: ModelRuntime | None) -> bool:
    """
    Say whether the engine has a model loaded.

    :param ModelRuntime | None runtime: The engine, or None.
    :returns: True when it lists a loaded model; False when none is, no
        runtime was given or the engine cannot be asked.
    :rtype: bool
    """
    if runtime is None:
        return False
    try:
        return bool(runtime.running())
    except ProviderError:
        return False
