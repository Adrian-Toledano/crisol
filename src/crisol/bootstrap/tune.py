"""Wiring of the tune command.

The file is ordered constants, then functions.
"""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.model_apply import run_apply
from crisol.application.model_edit import (
    find_base,
)
from crisol.application.model_remove import RemoveTools
from crisol.application.tuning.cpu_backend import cpu_tune_blocker
from crisol.application.tuning.guard_items import load_guard_items
from crisol.application.tuning.plan_service import ExperimentSource
from crisol.application.tuning.reload_check import setting_in_force
from crisol.application.tuning.run_one import ReloadCheck, RunDeps
from crisol.application.tuning.tools import TuneError, TuneTools
from crisol.application.tuning.tune_parts import TuneParts
from crisol.application.tuning.tune_tools import build_tools
from crisol.bootstrap.models import (
    build_apply_tools,
    build_edit_tools,
    build_remove_tools,
)
from crisol.bootstrap.ports import build_provider, build_runtime
from crisol.config.bench_cases import load_bench_cases
from crisol.config.experiment_file import load_experiment
from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError, InvalidGguf
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ModelSpec,
)
from crisol.domain.ports import (
    GpuSensor,
)
from crisol.domain.tuning import Experiment, RunSetting
from crisol.infrastructure.fakes import (
    FakeGpuSensor,
)
from crisol.infrastructure.gguf.reader import (
    read_gguf_header,
)
from crisol.infrastructure.llamaswap.server_state import read_server_state
from crisol.infrastructure.sensors.nvidia_smi_sensor import NvidiaSmiSensor

FALLBACK_CONTEXT = 4096


def build_tune_tools(settings: Settings) -> TuneTools:
    """
    Join the tuning pieces into the tools `crisol tune` calls.

    :param Settings settings: Supplies the experiment and results folders,
        the models file, the runtime, the provider and the hardware.
    :returns: The tools. Plan, report, choose and the estimates need no
        GPU; a tool that runs the model raises `TuneError` when no GPU
        sensor answers.
    :rtype: TuneTools
    """
    return build_tools(build_tune_parts(settings))


def build_tune_parts(settings: Settings) -> TuneParts:
    """
    Build the adapters and files the tune tools need.

    :param Settings settings: The user settings.
    :returns: The parts.
    :rtype: TuneParts
    """
    bench_root = settings.bench_prompts.parent
    return TuneParts(
        source=ExperimentSource(load_experiment, settings.tune_dir),
        make_deps=build_run_deps(settings),
        named_edit=build_edit_tools(settings),
        guard_items=lambda suite, count: load_guard_items(
            bench_root, suite, count
        ),
        now=lambda: datetime.now(UTC),
    )


def build_gpu_sensor(settings: Settings) -> GpuSensor:
    """
    Create the `GpuSensor` the settings ask for.

    :param Settings settings: Supplies `hardware`.
    :returns: The nvidia-smi sensor for "nvidia-smi", else a fake that
        sees no GPU (every read is None).
    :rtype: GpuSensor
    """
    if settings.hardware == "nvidia-smi":
        return NvidiaSmiSensor()
    return FakeGpuSensor(())


def build_run_deps(
    settings: Settings,
) -> Callable[[Experiment, Path], RunDeps]:
    """
    Create the function that builds what one run needs.

    :param Settings settings: The user settings.
    :returns: A function from the experiment and its `runs.csv` path to
        the dependencies. It raises `TuneError` when no GPU sensor
        answers (CUDA backend), the CPU backend cannot run the
        experiment, the bench case is missing or `models.yaml` is unusable.
    :rtype: Callable[[Experiment, Path], RunDeps]
    """
    scratch = build_scratch_tools(settings)
    reloaded = build_reload_check(settings)

    def make(experiment: Experiment, runs_path: Path) -> RunDeps:
        sensor = pick_sensor(settings, experiment)
        spec = find_model(settings, experiment.model)
        header = read_header(settings, spec)
        return RunDeps(
            experiment=experiment,
            edit=scratch,
            provider=build_provider(settings),
            runtime=build_runtime(settings),
            sensor=sensor,
            prompt=read_prompt(settings, experiment.measurement.case),
            runs_path=runs_path,
            reloaded=reloaded,
            clock=time.monotonic,
            sleep=time.sleep,
            now=lambda: datetime.now(UTC),
            default_context=spec.context_length or FALLBACK_CONTEXT,
            header=header,
        )

    return make


def pick_sensor(settings: Settings, experiment: Experiment) -> GpuSensor:
    """
    Choose the sensor of a run, or refuse a run that cannot be measured.

    :param Settings settings: Supplies `backend` and `hardware`.
    :param Experiment experiment: The experiment about to run.
    :returns: On the CPU backend a sensor that reads nothing (the GPU
        responses are left out); else the GPU sensor, which must answer.
    :rtype: GpuSensor
    :raises TuneError: If the CPU backend cannot run the experiment, or
        no GPU sensor answers on the CUDA backend.
    """
    if settings.backend == "cpu":
        reason = cpu_tune_blocker(experiment)
        if reason is not None:
            raise TuneError(reason)
        return FakeGpuSensor(())
    sensor = build_gpu_sensor(settings)
    if sensor.read() is None:
        raise TuneError(
            "no GPU sensor answered: set `hardware: nvidia-smi` in the "
            "settings and check that `nvidia-smi` works"
        )
    return sensor


def build_scratch_tools(settings: Settings) -> RemoveTools:
    """
    Create the file work that writes and removes the scratch preset.

    With llama-swap, every change of `models.yaml` is followed by the same
    write of the llama-swap config that `crisol model apply` makes, so the
    running server sees the new setting. Without it (the fake runtime)
    only `models.yaml` changes.

    :param Settings settings: The user settings.
    :returns: The tools.
    :rtype: RemoveTools
    """
    tools = build_remove_tools(settings)
    if settings.runtime != "llamaswap":
        return tools
    apply_tools = build_apply_tools(settings)
    write_models = tools.edit.write_models

    def write_and_apply(text: str) -> None:
        write_models(text)
        run_apply(apply_tools, lambda _question: True, True)

    edit = replace(tools.edit, write_models=write_and_apply)
    return replace(tools, edit=edit)


def build_reload_check(settings: Settings) -> ReloadCheck:
    """
    Create the check that the server runs the setting just applied.

    :param Settings settings: Supplies `runtime`, `base_url` and the
        models file.
    :returns: For "llamaswap", a check that asks the server for its real
        context and command line (spike S1: a request right after a
        change can reach the old process); for the fake runtime, one that
        is always true.
    :rtype: ReloadCheck
    """
    if settings.runtime != "llamaswap":
        return lambda _model_id, _setting: True
    expected = build_expected_context(settings)
    base_url = settings.base_url

    def reloaded(model_id: ModelId, setting: RunSetting) -> bool:
        state = read_server_state(base_url, str(model_id))
        if state is None:
            return False
        context = expected(model_id, setting)
        return setting_in_force(state.n_ctx, state.cmd, setting, context)

    return reloaded


def build_expected_context(
    settings: Settings,
) -> Callable[[ModelId, RunSetting], int | None]:
    """
    Create the function that says which context a setting leads to.

    :param Settings settings: Supplies the models file.
    :returns: A function that gives the setting's own context, else the
        registered context of the base model, else None.
    :rtype: Callable[[ModelId, RunSetting], int | None]
    """

    def expected(model_id: ModelId, setting: RunSetting) -> int | None:
        if setting.context_length is not None:
            return setting.context_length
        try:
            return find_model(settings, model_id.base).context_length
        except TuneError:
            return None

    return expected


def find_model(settings: Settings, model_id: str) -> ModelSpec:
    """
    Find a registered base model in `models.yaml`.

    :param Settings settings: Supplies the models file.
    :param str model_id: The base model id.
    :returns: The spec.
    :rtype: ModelSpec
    :raises TuneError: If the file cannot be read or the model is not in
        it.
    """
    tools = build_edit_tools(settings)
    try:
        specs, _ = tools.parse(tools.read_text())
    except (ConfigError, OSError) as error:
        raise TuneError(f"cannot read the models file: {error}") from error
    spec = find_base(specs, model_id)
    if spec is None:
        raise TuneError(f"model '{model_id}' is not registered")
    return spec


def read_header(settings: Settings, spec: ModelSpec) -> GgufHeader | None:
    """
    Read the GGUF header of a model, if its file can be read.

    :param Settings settings: Supplies the models folder.
    :param ModelSpec spec: The model.
    :returns: The header, or None when the model has no file or it cannot
        be read (the computed responses are then left out).
    :rtype: GgufHeader | None
    """
    if spec.file is None:
        return None
    try:
        return read_gguf_header(settings.models_dir / spec.file)
    except InvalidGguf:
        return None


def read_prompt(settings: Settings, case: str) -> str:
    """
    Read the prompt of a bench case.

    :param Settings settings: Supplies the bench prompts file.
    :param str case: The case name.
    :returns: The prompt text.
    :rtype: str
    :raises TuneError: If the file is invalid or has no such case.
    """
    try:
        cases = load_bench_cases(settings.bench_prompts)
    except ConfigError as error:
        raise TuneError(str(error)) from error
    for found in cases:
        if found.name == case:
            return found.prompt
    raise TuneError(
        f"bench case '{case}' not found in {settings.bench_prompts}"
    )
