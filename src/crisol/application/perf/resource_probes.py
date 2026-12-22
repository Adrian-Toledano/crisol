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
SITTING_MARGIN_MB = 300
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


@dataclass(slots=True)
class SittingBaseline:
    """
    The foreign GPU memory read at the start of one perf sitting.

    One holder is shared by every probe of a sitting. The first reading
    within the limit is kept; later probes may not see more than the
    margin above it.

    :ivar int | None mb: MiB held by other programs at the first
        successful reading, or None before it.
    """

    mb: int | None = None


def sitting_limit_mb(
    ceiling_mb: int,
    margin_mb: int,
    baseline: SittingBaseline | None,
) -> int:
    """
    Give the foreign memory a probe may see, never above the ceiling.

    :param int ceiling_mb: The absolute limit in MiB.
    :param int margin_mb: MiB allowed above the sitting baseline.
    :param SittingBaseline | None baseline: The holder, or None.
    :returns: The ceiling, or baseline plus margin when that is lower.
    :rtype: int
    """
    if baseline is None or baseline.mb is None:
        return ceiling_mb
    return min(ceiling_mb, baseline.mb + margin_mb)


def record_baseline(baseline: SittingBaseline | None, used_mb: int) -> None:
    """
    Keep the first reading within the limit as the sitting baseline.

    :param SittingBaseline | None baseline: The holder, or None.
    :param int used_mb: A reading in MiB that passed the limit.
    :returns: None. An empty holder now holds the reading; a filled one
        is left as it is.
    :rtype: None
    """
    if baseline is not None and baseline.mb is None:
        baseline.mb = used_mb


def limit_text(limit_mb: int, baseline: SittingBaseline | None) -> str:
    """
    Say the limit, with the reading at the start of the sitting.

    :param int limit_mb: The limit in MiB that applied.
    :param SittingBaseline | None baseline: The holder, or None.
    :returns: The text for a refusal note.
    :rtype: str
    """
    if baseline is None or baseline.mb is None:
        return f"limit {limit_mb} MiB"
    return (
        f"{baseline.mb} MiB at the start of this sitting, limit {limit_mb} MiB"
    )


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
    baseline: SittingBaseline | None = None,
    margin_mb: int = SITTING_MARGIN_MB,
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
    :param SittingBaseline | None baseline: The sitting's first reading;
        the limit becomes the lower of `threshold_mb` and the reading
        plus `margin_mb`. The first reading within the limit is recorded
        in it. None applies `threshold_mb` alone.
    :param int margin_mb: MiB allowed above the baseline.
    :returns: The reason to refuse, or None when the GPU is free or no
        GPU answers.
    :rtype: str | None
    """
    sleep(settle_seconds)
    gpus = detector.detect().gpus
    if not gpus:
        return None
    gpu = gpus[0]
    limit = sitting_limit_mb(threshold_mb, margin_mb, baseline)
    if gpu.vram_used_mb <= limit:
        record_baseline(baseline, gpu.vram_used_mb)
        return None
    holders = holder_text(gpu)
    reason = (
        f"other programs hold {gpu.vram_used_mb} MiB of GPU memory now "
        f"({limit_text(limit, baseline)}): {holders}"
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
