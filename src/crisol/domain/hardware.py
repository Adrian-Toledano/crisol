"""Hardware entities: what the machine offers to run models."""

from dataclasses import dataclass
from typing import Literal

Backend = Literal["cuda", "cpu"]


@dataclass(frozen=True, slots=True)
class GpuInfo:
    """
    One GPU and what it is doing now.

    Crisol supports a single GPU; callers use `gpus[0]` of the profile
    (see docs/backlog.md for multi-GPU).

    :ivar int index: The GPU index, unique in a profile.
    :ivar str name: The marketing name.
    :ivar int vram_total_mb: Total VRAM in MiB.
    :ivar int vram_used_mb: VRAM in use in MiB, at most the total.
    :ivar str | None driver: The driver version, or None when unknown.
    :ivar tuple[str, ...] compute_processes: The processes holding a compute
        context on this GPU, each as `"<pid>:<process name>"`. Empty when
        the GPU is idle, or when `compute_known` is False.
    :ivar bool compute_known: False when the compute-process query failed,
        so `compute_processes` says nothing (it is empty because it is
        unknown, not because the GPU is idle). True by default.
    """

    index: int
    name: str
    vram_total_mb: int
    vram_used_mb: int
    driver: str | None
    compute_processes: tuple[str, ...]
    compute_known: bool = True


@dataclass(frozen=True, slots=True)
class HardwareProfile:
    """
    The hardware found on this machine.

    Crisol supports a single GPU. `gpus` is a tuple so multi-GPU support
    can be added later (see docs/backlog.md); callers use gpus[0].

    :ivar tuple[GpuInfo, ...] gpus: The GPUs. May be empty, which is not an
        error: it means none was found, the tools are missing, or the CPU
        backend is in use (then `ram_total_mb` is the budget for models).
    :ivar int ram_total_mb: Total system RAM in MiB. 0 means it could not
        be read.
    """

    gpus: tuple[GpuInfo, ...]
    ram_total_mb: int
