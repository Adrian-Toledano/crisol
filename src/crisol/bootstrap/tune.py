"""Wiring of the tune command.

The file is ordered constants, then functions.
"""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.doctor.deep_checks import DeepProbes as DeepProbes
from crisol.application.doctor.editor_checks import (
    ServedSource as ServedSource,
)
from crisol.application.doctor.model_checks import EnvSource as EnvSource
from crisol.application.doctor.model_checks import FilesSource as FilesSource
from crisol.application.doctor.ui_checks import (
    TagSource as TagSource,
)
from crisol.application.doctor.ui_checks import (
    UrlProbe as UrlProbe,
)
from crisol.application.editor_entries import EditorSource as EditorSource
from crisol.application.model_apply import ApplyTools as ApplyTools
from crisol.application.model_apply import run_apply
from crisol.application.model_catalog import ModelCatalog as ModelCatalog
from crisol.application.model_edit import (
    COMPOSE_FILE_NAME as COMPOSE_FILE_NAME,
)
from crisol.application.model_edit import (
    ConfigWrite as ConfigWrite,
)
from crisol.application.model_edit import (
    EditTools as EditTools,
)
from crisol.application.model_edit import (
    ModelEditError as ModelEditError,
)
from crisol.application.model_edit import (
    find_base,
)
from crisol.application.model_pull import HeaderParser as HeaderParser
from crisol.application.model_remove import RemoveTools
from crisol.application.runtime_control import RuntimeTools as RuntimeTools
from crisol.application.safe_write import SafeWriter as SafeWriter
from crisol.application.tuning.guard_items import load_guard_items
from crisol.application.tuning.plan_service import ExperimentSource
from crisol.application.tuning.reload_check import setting_in_force
from crisol.application.tuning.run_one import ReloadCheck, RunDeps
from crisol.application.tuning.tools import TuneError, TuneTools
from crisol.application.tuning.tune_parts import TuneParts
from crisol.application.tuning.tune_tools import build_tools
from crisol.application.ui import (
    UiController as UiController,
)
from crisol.application.ui import (
    UiReadiness as UiReadiness,
)
from crisol.bootstrap.models import (
    build_apply_tools,
    build_edit_tools,
    build_remove_tools,
)
from crisol.bootstrap.ports import build_provider, build_runtime
from crisol.config.bench_cases import load_bench_cases
from crisol.config.experiment_file import load_experiment
from crisol.config.settings import ConfigError, Settings
from crisol.domain.errors import InvalidGguf
from crisol.domain.gguf import GgufHeader
from crisol.domain.hardware import HardwareProfile as HardwareProfile
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ConfiguredModel as ConfiguredModel,
)
from crisol.domain.models import (
    ModelRole as ModelRole,
)
from crisol.domain.models import (
    ModelSpec,
)
from crisol.domain.models import (
    SharedSettings as SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration as EditorIntegration,
)
from crisol.domain.ports import (
    GpuSensor,
)
from crisol.domain.ports import (
    LLMProvider as LLMProvider,
)
from crisol.domain.ports import (
    ModelConfigSource as ModelConfigSource,
)
from crisol.domain.ports import (
    ModelRegistry as ModelRegistry,
)
from crisol.domain.ports import (
    ModelRuntime as ModelRuntime,
)
from crisol.domain.ports import (
    ModelStore as ModelStore,
)
from crisol.domain.tuning import Experiment, RunSetting
from crisol.infrastructure.compose.commands import (
    capture_stdout as capture_stdout,
)
from crisol.infrastructure.compose.commands import (
    run_captured as run_captured,
)
from crisol.infrastructure.compose.commands import (
    run_command as run_command,
)
from crisol.infrastructure.compose.probes import http_status as http_status
from crisol.infrastructure.editors.continue_editor import (
    ContinueIntegration as ContinueIntegration,
)
from crisol.infrastructure.editors.copilot_editor import (
    CopilotIntegration as CopilotIntegration,
)
from crisol.infrastructure.fakes import (
    FakeGpuSensor,
)
from crisol.infrastructure.fakes import (
    FakeHardware as FakeHardware,
)
from crisol.infrastructure.fakes import (
    FakeLLMProvider as FakeLLMProvider,
)
from crisol.infrastructure.fakes import (
    FakeModelConfigSource as FakeModelConfigSource,
)
from crisol.infrastructure.fakes import (
    FakeRuntime as FakeRuntime,
)
from crisol.infrastructure.fakes import (
    InMemoryRegistry as InMemoryRegistry,
)
from crisol.infrastructure.fakes.model_store import (
    FakeModelStore as FakeModelStore,
)
from crisol.infrastructure.files.safe_write import safe_write as safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head as parse_gguf_head,
)
from crisol.infrastructure.gguf.reader import (
    read_gguf_header,
)
from crisol.infrastructure.hardware.nvidia_smi import (
    NvidiaSmiDetector as NvidiaSmiDetector,
)
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader as LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.deep_probes import (
    DEFAULT_TIMEOUT_SECONDS as DEFAULT_TIMEOUT_SECONDS,
)
from crisol.infrastructure.llamaswap.deep_probes import (
    run_deep_probes as run_deep_probes,
)
from crisol.infrastructure.llamaswap.runtime import (
    LlamaSwapRuntime as LlamaSwapRuntime,
)
from crisol.infrastructure.llamaswap.served_models import (
    read_served_models as read_served_models,
)
from crisol.infrastructure.llamaswap.server_state import read_server_state
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid as ConfigInvalid,
)
from crisol.infrastructure.llamaswap.validate import (
    Validation as Validation,
)
from crisol.infrastructure.llamaswap.validate import (
    compose_target as compose_target,
)
from crisol.infrastructure.llamaswap.validate import (
    write_validated as write_validated,
)
from crisol.infrastructure.modelstore.http_store import (
    HttpModelStore as HttpModelStore,
)
from crisol.infrastructure.modelstore.hub_store import (
    HubModelStore as HubModelStore,
)
from crisol.infrastructure.openai_compat.provider import (
    OpenAICompatProvider as OpenAICompatProvider,
)
from crisol.infrastructure.registry.yaml_registry import (
    YamlModelRegistry as YamlModelRegistry,
)
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry as delete_entry,
)
from crisol.infrastructure.registry.yaml_writer import (
    parse_models_text as parse_models_text,
)
from crisol.infrastructure.registry.yaml_writer import (
    splice_entry as splice_entry,
)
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
        answers, the bench case is missing or `models.yaml` is unusable.
    :rtype: Callable[[Experiment, Path], RunDeps]
    """
    scratch = build_scratch_tools(settings)
    reloaded = build_reload_check(settings)

    def make(experiment: Experiment, runs_path: Path) -> RunDeps:
        sensor = build_gpu_sensor(settings)
        if sensor.read() is None:
            raise TuneError(
                "no GPU sensor answered: set `hardware: nvidia-smi` in the "
                "settings and check that `nvidia-smi` works"
            )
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
