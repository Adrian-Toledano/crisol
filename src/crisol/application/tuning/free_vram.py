"""Free VRAM and the extra context tokens that still fit.

Formulas:

    free MiB = mem_total_mb - mem_used_mb          (from one reading)
    extra tokens = (free MiB - reserve MiB) * 1 MiB
                   // KV bytes per token, never below 0

The bytes per token come from `kv_estimate` and share its caveat: the
KV formula is checked against the real load log in spike S5.

The file is ordered constants, then functions.
"""

from crisol.application.tuning.kv_estimate import kv_bytes_per_token
from crisol.domain.gguf import GgufHeader
from crisol.domain.tuning_runs import GpuReading

MIB = 1024**2


def free_vram_mb(reading: GpuReading) -> int:
    """
    Compute the free VRAM of a reading.

    :param GpuReading reading: A sensor reading.
    :returns: mem_total_mb - mem_used_mb, zero or more.
    :rtype: int
    """
    return reading.mem_total_mb - reading.mem_used_mb


def extra_context_tokens(
    free_mb: int,
    header: GgufHeader,
    k_type: str,
    v_type: str,
    reserve_mb: int,
) -> int:
    """
    Count the context tokens that still fit in the free memory.

    :param int free_mb: Free VRAM in MiB, zero or more.
    :param GgufHeader header: The model's attention geometry.
    :param str k_type: The K cache type.
    :param str v_type: The V cache type.
    :param int reserve_mb: MiB kept back as headroom, zero or more.
    :returns: Whole tokens, zero when the reserve is not covered.
    :rtype: int
    :raises ValueError: If a memory number is negative or a type is
        unknown.
    """
    if free_mb < 0:
        raise ValueError("free_mb must be zero or more")
    if reserve_mb < 0:
        raise ValueError("reserve_mb must be zero or more")
    usable = max(free_mb - reserve_mb, 0) * MIB
    return usable // kv_bytes_per_token(header, k_type, v_type)
