"""Check whether a model's weights plus KV cache fit in VRAM (or RAM).

The check is pure: sizes in, a frozen result out. It never reads files
and never raises for "does not fit"; it returns `fits=False` and the
caller warns (`--force` overrides later, plan Phase 4).

The file is ordered constants, classes, then functions.

Calibration note: `OVERHEAD_BYTES` was fitted to exactly two measured
models (1.7B-Q8 and 8B-Q4), so those tests are calibration checks, not
independent validation. A third data point is needed before trusting the
estimate on other architectures.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from crisol.domain.context_size import padded_context
from crisol.domain.kv_cache import side_bytes
from crisol.domain.sizes import MIB

# Fixed headroom for the compute buffers and the CUDA context, in bytes.
#
# Calibration at ctx 16384, q8_0 cache, measured on the RTX 4060:
#   1.7B-Q8: weights 1,834,426,016 (1749.4 MiB) + KV 28*8*256 elements
#     * 16384 * 34/32 = 998,244,352 (952.0 MiB) = 2701.4 MiB; measured
#     ~3.4 GiB = 3481.6 MiB, so the overhead was ~780 MiB.
#   8B-Q4: weights 5,027,783,488 (4794.9 MiB) + KV 1,283,457,024
#     (1224.0 MiB) = 6018.9 MiB; measured ~6.4 GiB = 6553.6 MiB, so the
#     overhead was ~535 MiB.
# One constant of 656 MiB (the midpoint) gives 3357 MiB and 6675 MiB:
# -125 MiB and +121 MiB, inside the stated tolerance of 150 MiB. The two
# real overheads differ because compute buffers depend on the model and
# on --ubatch-size, so the estimate is approximate by design.
OVERHEAD_BYTES = 656 * MIB

# On the CPU backend the models share the RAM with the system, so the
# budget is this share of the total RAM (the hardware port has no free-RAM
# figure). An owner-delegated design choice (ADR-0039).
CPU_RAM_HEADROOM = 0.8


class CacheType(StrEnum):
    """
    A KV cache element type.

    The value is the llama.cpp name. See `crisol.domain.kv_cache`.
    """

    F16 = "f16"
    Q8_0 = "q8_0"
    Q4_0 = "q4_0"


class EstimateKind(StrEnum):
    """
    How the estimate was made.

    FULL: weights, KV cache and overhead, all in VRAM.
    NOT_ESTIMATED: the model offloads experts to RAM (`--n-cpu-moe`), so
    the sizes are an upper bound and `fits` is not a verdict.
    """

    FULL = "full"
    NOT_ESTIMATED = "not_estimated"


@dataclass(frozen=True, slots=True)
class FitResult:
    """
    The outcome of a fit check.

    For NOT_ESTIMATED the byte fields are the upper bound with all
    weights in VRAM, `fits` is True (nothing is blocked) and the message
    says the model was not estimated.

    :ivar bool fits: True when required_bytes <= available_bytes.
    :ivar int weights_bytes: The GGUF weights size.
    :ivar int kv_bytes: The KV cache size.
    :ivar int overhead_bytes: The fixed headroom (`OVERHEAD_BYTES`).
    :ivar int required_bytes: weights + KV + overhead.
    :ivar int available_bytes: The VRAM offered.
    :ivar int margin_bytes: available - required, negative when short.
    :ivar EstimateKind estimate_kind: How the estimate was made.
    :ivar str message: A human sentence for the CLI.
    """

    fits: bool
    weights_bytes: int
    kv_bytes: int
    overhead_bytes: int
    required_bytes: int
    available_bytes: int
    margin_bytes: int
    estimate_kind: EstimateKind
    message: str


def check_fit(
    weights_bytes: int,
    kv_elements_per_token: int,
    context_length: int,
    cache_type: CacheType,
    available_bytes: int,
    cpu_moe: bool = False,
    on_cpu: bool = False,
) -> FitResult:
    """
    Estimate the VRAM a model needs and compare it with what is free.

    required = weights + kv_elements_per_token * context * bytes per
    element + `OVERHEAD_BYTES`. Example, Qwen3-8B-Q4 at ctx 16384, q8_0:
    5,027,783,488 + 73,728 * 16384 * 34/32 (1,283,457,024) + 656 MiB
    (687,865,856) = 6,999,106,368 bytes (6.52 GiB).

    :param int weights_bytes: The GGUF weights size, at least 1.
    :param int kv_elements_per_token: `GgufHeader.kv_elements_per_token`.
    :param int context_length: The `--ctx-size`, at least 1.
    :param CacheType cache_type: The KV cache type.
    :param int available_bytes: The VRAM offered, at least 1; on the CPU
        backend the total system RAM.
    :param bool cpu_moe: True when the model uses `--n-cpu-moe`.
    :param bool on_cpu: True for the CPU backend: `available_bytes` is
        the total system RAM and the budget is `CPU_RAM_HEADROOM` of it,
        there is no CUDA overhead, and messages say RAM.
    :returns: The result; never raises for "does not fit".
    :rtype: FitResult
    :raises ValueError: If a number is zero or negative.
    """
    require_positive(
        weights_bytes=weights_bytes,
        kv_elements_per_token=kv_elements_per_token,
        context_length=context_length,
        available_bytes=available_bytes,
    )
    kv_bytes = compute_kv_bytes(
        kv_elements_per_token, context_length, cache_type
    )
    overhead = 0 if on_cpu else OVERHEAD_BYTES
    if on_cpu:
        available_bytes = int(available_bytes * CPU_RAM_HEADROOM)
    required = weights_bytes + kv_bytes + overhead
    margin = available_bytes - required
    kind = EstimateKind.NOT_ESTIMATED if cpu_moe else EstimateKind.FULL
    fits = margin >= 0 or cpu_moe
    return FitResult(
        fits=fits,
        weights_bytes=weights_bytes,
        kv_bytes=kv_bytes,
        overhead_bytes=overhead,
        required_bytes=required,
        available_bytes=available_bytes,
        margin_bytes=margin,
        estimate_kind=kind,
        message=build_message(
            kind, required, available_bytes, margin, memory_name(on_cpu)
        ),
    )


def memory_name(on_cpu: bool) -> str:
    """
    Name the memory the message talks about.

    :param bool on_cpu: True for the CPU backend.
    :returns: The RAM budget wording on the CPU; empty for VRAM, which the
        message leaves unnamed.
    :rtype: str
    """
    if not on_cpu:
        return ""
    percent = round(CPU_RAM_HEADROOM * 100)
    return f"RAM ({percent} percent of total RAM)"


def require_positive(**values: int) -> None:
    """
    Reject zero and negative numbers.

    :param int values: Named numbers.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: Naming the first bad argument.
    """
    for name, value in values.items():
        if value < 1:
            raise ValueError(f"{name} must be at least 1")


def compute_kv_bytes(
    kv_elements_per_token: int, context_length: int, cache_type: CacheType
) -> int:
    """
    Compute the KV cache size with exact integer math.

    :param int kv_elements_per_token: K and V elements for one token.
    :param int context_length: The context asked for; the server
        allocates it rounded up to 256.
    :param CacheType cache_type: The cache type.
    :returns: elements * padded context * bytes per element.
    :rtype: int
    """
    elements = kv_elements_per_token * padded_context(context_length)
    return side_bytes(elements, cache_type.value)


def build_message(
    kind: EstimateKind,
    required: int,
    available: int,
    margin: int,
    memory: str = "",
) -> str:
    """
    Build the sentence for the CLI.

    :param EstimateKind kind: How the estimate was made.
    :param int required: Estimated bytes needed.
    :param int available: Bytes offered.
    :param int margin: available - required.
    :param str memory: "RAM" to name the memory; empty for VRAM, which the
        message leaves unnamed.
    :returns: The message.
    :rtype: str
    """
    offered = f"{mib(available)} MiB" + (f" {memory}" if memory else "")
    need = f"needs about {mib(required)} MiB of {offered}"
    if kind is EstimateKind.NOT_ESTIMATED:
        return (
            "not estimated: the model uses --n-cpu-moe, so part of the "
            f"weights live in RAM (upper bound {need})"
        )
    if margin >= 0:
        return f"fits: {need}, {mib(margin)} MiB to spare"
    return f"does not fit: {need}, short by {mib(-margin)} MiB"


def mib(value: int) -> int:
    """
    Convert bytes to whole MiB.

    :param int value: Bytes.
    :returns: MiB, rounded down.
    :rtype: int
    """
    return value // MIB


def cache_type_from_flags(text: str) -> CacheType:
    """
    Read the KV cache type from llama-server flags.

    Accepts `--cache-type-k`, `-ctk` and the `=` form, and the V
    equivalents. A missing flag means f16 (the llama.cpp default).

    :param str text: The flag text (base text plus extra flags).
    :returns: The cache type when K and V agree.
    :rtype: CacheType
    :raises ValueError: If K and V differ or the type is unsupported.
    """
    k_flags = ("--cache-type-k", "-ctk")
    v_flags = ("--cache-type-v", "-ctv")
    k_type = flag_value(text, k_flags)
    v_type = flag_value(text, v_flags)
    if k_type != v_type:
        raise ValueError(
            f"cache types differ (k={k_type}, v={v_type}); not supported"
        )
    try:
        return CacheType(k_type)
    except ValueError:
        raise ValueError(f"unsupported cache type: {k_type}") from None


def flag_value(text: str, names: tuple[str, ...]) -> str:
    """
    Find the value of the last occurrence of a flag.

    :param str text: The flag text.
    :param tuple[str, ...] names: The accepted spellings.
    :returns: The value, or `f16` when the flag is absent.
    :rtype: str
    """
    spellings = "|".join(re.escape(name) for name in names)
    pattern = rf"(?<!\S)(?:{spellings})(?:=|\s+)(\S+)"
    matches = re.findall(pattern, text)
    return matches[-1] if matches else "f16"


def uses_cpu_moe(text: str) -> bool:
    """
    Tell whether the flags offload experts to RAM.

    :param str text: The flag text.
    :returns: True for `--n-cpu-moe` (any form) or `--cpu-moe`.
    :rtype: bool
    """
    cpu_moe_flags = ("--n-cpu-moe", "--cpu-moe")
    for flag in cpu_moe_flags:
        if re.search(rf"(?<!\S){re.escape(flag)}(?:=|\s|$)", text):
            return True
    return False
