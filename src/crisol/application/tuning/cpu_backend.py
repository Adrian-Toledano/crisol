"""What a tuning experiment cannot do on the CPU backend (ADR-0039).

Pure checks on an experiment: no I/O. With `backend: cpu` there is no GPU
sensor, no layer is offloaded and the KV cache is not quantized, so a
factor on those flags changes nothing and a response read from the GPU
cannot be known.

The file is ordered constants, then functions.
"""

from collections.abc import Iterator

from crisol.application.cpu_flags import DROPPED_FLAGS, LAYERS_FLAGS
from crisol.domain.tuning import Experiment, Factor

NO_EFFECT_FLAGS = LAYERS_FLAGS + DROPPED_FLAGS
GPU_RESPONSES = (
    "vram_used_mb",
    "vram_free_mb",
    "gpu_temp_c",
    "gpu_clock_mhz",
    "throttle_share",
    "power_w",
    "energy_j_per_token",
)


def cpu_tune_blocker(experiment: Experiment) -> str | None:
    """
    Say why an experiment cannot run on the CPU backend.

    :param Experiment experiment: The experiment.
    :returns: A one-line reason, or None when it can run. GPU responses
        that are only listed (not the objective, not a limit) are left
        out of the results and do not block it.
    :rtype: str | None
    """
    for factor in experiment.factors:
        if sets_gpu_flag(factor):
            return (
                f"factor '{factor.name}' sets a GPU flag that does "
                "nothing on the CPU backend"
            )
    for response in needed_responses(experiment):
        if response in GPU_RESPONSES:
            return (
                f"response '{response}' needs a GPU sensor, which the "
                "CPU backend does not have"
            )
    return None


def sets_gpu_flag(factor: Factor) -> bool:
    """
    Tell whether a factor sets a flag the CPU backend ignores.

    :param Factor factor: The factor.
    :returns: True when its flag, or a flag of one of its levels, is a
        layers or GPU-only flag.
    :rtype: bool
    """
    return any(
        line.split()[0] in NO_EFFECT_FLAGS for line in factor_lines(factor)
    )


def factor_lines(factor: Factor) -> Iterator[str]:
    """
    List the flag lines a factor can set.

    :param Factor factor: The factor.
    :returns: The flag of a numeric factor, or every line of every level.
    :rtype: Iterator[str]
    """
    if factor.flag is not None:
        yield factor.flag
    for level in factor.levels:
        yield from level.flags


def needed_responses(experiment: Experiment) -> tuple[str, ...]:
    """
    List the responses the objective and the limits depend on.

    :param Experiment experiment: The experiment.
    :returns: The objective's response, then each limit's.
    :rtype: tuple[str, ...]
    """
    limits = tuple(limit.response for limit in experiment.objective.limits)
    return (experiment.objective.response, *limits)
