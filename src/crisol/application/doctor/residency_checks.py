"""Doctor checks about model residency (plan section 7).

Residency is how long models stay loaded and what holds the GPU. Each check
gets only the ports it needs.

The file is ordered constants, classes, then functions.
"""

from pathlib import Path

from crisol.application.doctor.check import CheckResult, Status
from crisol.application.model_edit import COMPOSE_FILE_NAME
from crisol.domain.errors import ModelConfigError, ProviderError
from crisol.domain.hardware import Backend
from crisol.domain.models import RunningModel
from crisol.domain.ports import (
    HardwareDetector,
    ModelConfigSource,
    ModelRuntime,
)

SERVER_SKIPPED = CheckResult(
    Status.WARN, "skipped: server not reachable", None
)
CPU_SKIPPED = CheckResult(
    Status.PASS, "skipped: the CPU backend does not use a GPU", None
)


class TtlPolicyCheck:
    """
    Tells whether every configured model eventually unloads.

    An unreadable config is a WARN, not a FAIL: the file may live
    elsewhere, and the doctor must still work.

    :ivar str name: The label of the check.
    """

    name = "TTL policy"

    def __init__(self, config: ModelConfigSource) -> None:
        """
        Build the check.

        :param ModelConfigSource config: Where the models are configured.
        :returns: Nothing.
        :rtype: None
        """
        self._config = config

    def run(self) -> CheckResult:
        """
        Look for models with no effective ttl.

        :returns: PASS when all have a ttl. WARN naming the models that
            never unload, or WARN when the config cannot be read.
        :rtype: CheckResult
        """
        try:
            models = self._config.models()
        except ModelConfigError as error:
            return CheckResult(
                Status.WARN,
                f"cannot read the model config: {error}",
                "Set llama_swap_config in the settings to the file in use",
            )
        forever = [model.id for model in models if model.ttl is None]
        if forever:
            return CheckResult(
                Status.WARN,
                f"models never unload: {', '.join(forever)}",
                "Model never unloads; set ttl (ADR-0005)",
            )
        return CheckResult(Status.PASS, "every model has a ttl", None)


class MultipleRunningCheck:
    """
    Tells whether more than one model is loaded at once.

    :ivar str name: The label of the check.
    """

    name = "Multiple models running"

    def __init__(self, runtime: ModelRuntime) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine that lists loaded models.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime

    def run(self) -> CheckResult:
        """
        Count the running models.

        :returns: PASS for at most one, WARN listing them for more, and a
            "skipped" WARN when the server cannot be asked.
        :rtype: CheckResult
        """
        running = read_running(self._runtime)
        if running is None:
            return SERVER_SKIPPED
        if len(running) > 1:
            names = ", ".join(model.id for model in running)
            return CheckResult(
                Status.WARN,
                f"{len(running)} models are running: {names}",
                "Remove llama-swap groups or matrix entries; "
                "concurrent models block GPU idle",
            )
        return CheckResult(Status.PASS, "at most one model is running", None)


class OrphanedGpuProcessCheck:
    """
    Tells whether a process holds the GPU while no model is running.

    Crisol supports one GPU, so only the first one is inspected.

    :ivar str name: The label of the check.
    """

    name = "Orphaned GPU process"

    def __init__(
        self,
        runtime: ModelRuntime,
        hardware: HardwareDetector,
        config_file: Path,
        backend: Backend = "cuda",
    ) -> None:
        """
        Build the check.

        :param ModelRuntime runtime: The engine that lists loaded models.
        :param HardwareDetector hardware: Reports GPU compute processes.
        :param Path config_file: The llama-swap config file; the Compose
            file sits next to it.
        :param Backend backend: "cpu" skips the check: no GPU is in use.
        :returns: Nothing.
        :rtype: None
        """
        self._backend = backend
        self._runtime = runtime
        self._hardware = hardware
        self._config_file = config_file

    def run(self) -> CheckResult:
        """
        Compare the GPU's processes with the running models.

        :returns: A PASS that says "skipped" on the CPU backend. PASS when
            a model is running or the GPU is free. WARN
            listing the processes when nothing runs but the GPU is held.
            A WARN saying it could not tell when nothing runs and the
            compute processes are unknown. A "skipped" WARN when the
            server or the GPU is missing.
        :rtype: CheckResult
        """
        if self._backend == "cpu":
            return CPU_SKIPPED
        running = read_running(self._runtime)
        if running is None:
            return SERVER_SKIPPED
        gpus = self._hardware.detect().gpus
        if not gpus:
            return CheckResult(Status.WARN, "skipped: no GPU detected", None)
        if not gpus[0].compute_known and not running:
            return CheckResult(
                Status.WARN,
                "could not tell whether a process holds the GPU: the "
                "compute-process query failed",
                orphan_hint(self._config_file),
            )
        processes = gpus[0].compute_processes
        if processes and not running:
            return CheckResult(
                Status.WARN,
                f"GPU held while no model runs: {', '.join(processes)} "
                "(it may belong to another llama-swap instance)",
                orphan_hint(self._config_file),
            )
        return CheckResult(Status.PASS, "no orphaned GPU process", None)


def orphan_hint(config_file: Path) -> str:
    """
    Tell how to free a GPU held while no model runs.

    `crisol runtime recover` does both steps. The manual commands follow:
    the second recreates the container, which frees a GPU that the unload
    did not.

    :param Path config_file: The llama-swap config file; the Compose file
        sits next to it.
    :returns: The hint, with the command and the manual steps.
    :rtype: str
    """
    compose_file = config_file.with_name(COMPOSE_FILE_NAME)
    return (
        "Run 'crisol runtime recover', or by hand "
        "'crisol runtime unload --all'; if the GPU stays held, "
        f"run 'docker compose -f {compose_file} up -d --force-recreate "
        "llama-swap'"
    )


def read_running(runtime: ModelRuntime) -> list[RunningModel] | None:
    """
    List the running models, or say the server cannot be asked.

    :param ModelRuntime runtime: The engine.
    :returns: The running models, or None when the server is unreachable or
        fails while listing.
    :rtype: list[RunningModel] | None
    """
    if not runtime.is_reachable():
        return None
    try:
        return runtime.running()
    except ProviderError:
        return None
