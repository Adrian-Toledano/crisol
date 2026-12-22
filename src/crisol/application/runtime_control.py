"""The steps and text of `crisol runtime status` and `runtime unload`.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass

from crisol.domain.hardware import Backend, GpuInfo
from crisol.domain.models import RunningModel
from crisol.domain.ports import HardwareDetector, ModelRuntime

NOTHING_LOADED = "no model is loaded"
GPU_UNAVAILABLE = "GPU memory: unavailable (nvidia-smi could not be read)"
RAM_UNAVAILABLE = "System RAM: unavailable (it could not be read)"
UNLOAD_HINT = (
    "say what to unload: 'crisol runtime unload <model>' for one model or "
    "'crisol runtime unload --all' for every model"
)


class RuntimeCommandError(Exception):
    """
    The command was used wrongly; nothing was changed.
    """


@dataclass(frozen=True, slots=True)
class RuntimeTools:
    """
    What the runtime commands need.

    :ivar ModelRuntime runtime: The inference engine.
    :ivar HardwareDetector hardware: Reads the GPU memory (or the RAM).
    :ivar Backend backend: "cuda" (default) or "cpu": which memory line
        `status` prints.
    """

    runtime: ModelRuntime
    hardware: HardwareDetector
    backend: Backend = "cuda"


def run_status(tools: RuntimeTools) -> str:
    """
    Describe the loaded models and the GPU memory (RAM on the CPU backend).

    :param RuntimeTools tools: The runtime and the hardware.
    :returns: The text.
    :rtype: str
    :raises ProviderError: If the runtime cannot be asked.
    """
    running = tools.runtime.running()
    profile = tools.hardware.detect()
    return render_status(
        running, profile.gpus, profile.ram_total_mb, tools.backend
    )


def render_status(
    running: list[RunningModel],
    gpus: tuple[GpuInfo, ...],
    ram_total_mb: int = 0,
    backend: Backend = "cuda",
) -> str:
    """
    Write one line per loaded model, then the memory line.

    The runtime reports the configured idle ttl, not the time left.

    :param list[RunningModel] running: The loaded models.
    :param tuple[GpuInfo, ...] gpus: The GPUs found; empty when unknown.
    :param int ram_total_mb: Total RAM in MiB; 0 when unknown.
    :param Backend backend: "cpu" prints a RAM line instead of the GPU line.
    :returns: The lines, joined by newlines.
    :rtype: str
    """
    lines = [model_line(model) for model in running] or [NOTHING_LOADED]
    if backend == "cpu":
        lines.append(ram_line(ram_total_mb))
    else:
        lines.append(gpu_line(gpus))
    return "\n".join(lines)


def model_line(model: RunningModel) -> str:
    """
    Describe one loaded model.

    :param RunningModel model: The model.
    :returns: Its id, state and idle ttl.
    :rtype: str
    """
    if model.ttl is None:
        ttl = "never unloads"
    else:
        ttl = f"unloads after {int(model.ttl.total_seconds())} s idle"
    return f"{model.id}: {model.state}, {ttl}"


def gpu_line(gpus: tuple[GpuInfo, ...]) -> str:
    """
    Describe the memory of the first GPU.

    :param tuple[GpuInfo, ...] gpus: The GPUs found.
    :returns: The memory line, or the unavailable line when none.
    :rtype: str
    """
    if not gpus:
        return GPU_UNAVAILABLE
    gpu = gpus[0]
    return (
        f"GPU memory: {gpu.vram_used_mb} / {gpu.vram_total_mb} MiB "
        f"({gpu.name})"
    )


def ram_line(ram_total_mb: int) -> str:
    """
    Describe the system RAM, the memory models use on the CPU backend.

    :param int ram_total_mb: Total RAM in MiB; 0 when it could not be read.
    :returns: The RAM line.
    :rtype: str
    """
    if ram_total_mb < 1:
        return RAM_UNAVAILABLE
    return f"System RAM: {ram_total_mb} MiB total"


def run_unload(
    runtime: ModelRuntime, target: str | None, everything: bool
) -> str:
    """
    Unload one model or all of them.

    :param ModelRuntime runtime: The inference engine.
    :param str | None target: The id of the model to unload, or None.
    :param bool everything: True for `--all`.
    :returns: What was unloaded.
    :rtype: str
    :raises RuntimeCommandError: If not exactly one of target and
        everything was given; nothing is unloaded.
    :raises ModelNotFound: If the runtime does not know the id.
    :raises ProviderError: If the runtime cannot be asked.
    """
    if (target is None) == (not everything):
        raise RuntimeCommandError(UNLOAD_HINT)
    if target is not None:
        return unload_one(runtime, target)
    return unload_all(runtime)


def unload_one(runtime: ModelRuntime, target: str) -> str:
    """
    Unload one model and say whether it was loaded.

    The runtime is asked to unload it either way, so an unknown id still
    raises; llama-swap treats unloading an idle model as a no-op.

    :param ModelRuntime runtime: The inference engine.
    :param str target: The id to unload.
    :returns: `unloaded <id>`, or `not loaded: <id>` when it was idle.
    :rtype: str
    :raises ModelNotFound: If the runtime does not know the id.
    :raises ProviderError: If the runtime cannot be asked.
    """
    was_loaded = target in [model.id for model in runtime.running()]
    runtime.unload(target)
    if not was_loaded:
        return f"not loaded: {target}"
    return f"unloaded {target}"


def unload_all(runtime: ModelRuntime) -> str:
    """
    Unload every model and say which were loaded.

    :param ModelRuntime runtime: The inference engine.
    :returns: The ids unloaded, or the nothing-loaded line.
    :rtype: str
    :raises ProviderError: If the runtime cannot be asked.
    """
    names = [model.id for model in runtime.running()]
    runtime.unload_all()
    if not names:
        return NOTHING_LOADED
    return f"unloaded {', '.join(names)}"
