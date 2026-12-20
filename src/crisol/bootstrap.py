"""Composition root: the only module that instantiates adapters.

Everything else receives ports. To add an engine, add a branch here and
nowhere else.

The file is ordered classes, then functions.
"""

import shutil
import sys
import time
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cache, partial
from pathlib import Path

import crisol
from crisol.application.doctor.deep_checks import DeepProbes
from crisol.application.doctor.editor_checks import ServedSource
from crisol.application.doctor.model_checks import EnvSource, FilesSource
from crisol.application.doctor.ui_checks import (
    TagSource,
    UrlProbe,
)
from crisol.application.editor_entries import EditorSource
from crisol.application.model_apply import ApplyTools, run_apply
from crisol.application.model_catalog import ModelCatalog
from crisol.application.model_edit import (
    COMPOSE_FILE_NAME,
    ConfigWrite,
    EditTools,
    ModelEditError,
    find_base,
)
from crisol.application.model_pull import HeaderParser
from crisol.application.model_remove import RemoveTools
from crisol.application.perf.perf_parts import (
    BenchSetup,
    PerfFacts,
    PerfFiles,
    PerfParts,
)
from crisol.application.perf.perf_runners import ExecCommands
from crisol.application.perf.perf_store import describe_machine
from crisol.application.perf.resource_probes import foreign_gpu_blocker
from crisol.application.perf.stack_probes import GpuGuard, StackTools
from crisol.application.runtime_control import RuntimeTools
from crisol.application.safe_write import SafeWriter
from crisol.application.tuning.guard_items import load_guard_items
from crisol.application.tuning.plan_service import ExperimentSource
from crisol.application.tuning.reload_check import setting_in_force
from crisol.application.tuning.run_one import ReloadCheck, RunDeps
from crisol.application.tuning.tools import TuneError, TuneTools
from crisol.application.tuning.tune_parts import TuneParts
from crisol.application.tuning.tune_tools import build_tools
from crisol.application.ui import (
    UI_HOST,
    UI_PORT,
    UiController,
    UiReadiness,
)
from crisol.config.bench_cases import load_bench_cases
from crisol.config.experiment_file import load_experiment
from crisol.config.settings import ConfigError, Settings
from crisol.domain.errors import InvalidGguf
from crisol.domain.gguf import GgufHeader
from crisol.domain.hardware import HardwareProfile
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration,
    GpuSensor,
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
    ModelStore,
)
from crisol.domain.tuning import Experiment, RunSetting
from crisol.entrypoints.cli.perf_tools import PerfTools, assemble_perf_tools
from crisol.infrastructure.compose.commands import (
    capture_stdout,
    port_in_use,
    run_captured,
    run_command,
)
from crisol.infrastructure.compose.probes import http_status, read_env_file
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration
from crisol.infrastructure.fakes import (
    FakeGpuSensor,
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.files.safe_write import safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head,
    read_gguf_header,
)
from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.deep_probes import (
    DEFAULT_TIMEOUT_SECONDS,
    run_deep_probes,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.llamaswap.served_models import read_served_models
from crisol.infrastructure.llamaswap.server_state import read_server_state
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid,
    Validation,
    compose_target,
    write_validated,
)
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from crisol.infrastructure.perf.system import (
    FileStateGuard,
    read_cpu_name,
    read_git_dirty,
    read_git_sha,
    run_exec,
    run_peak_kb,
)
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry,
    parse_models_text,
    splice_entry,
)
from crisol.infrastructure.sensors.nvidia_smi_sensor import NvidiaSmiSensor

FAKE_RUNTIME_MODEL_ID = "fake-model"
LLAMA_SWAP_SERVICE = "llama-swap"
FALLBACK_CONTEXT = 4096
PERF_FOREIGN_GPU_MB = 1000
PERF_GPU_SETTLE_S = 2.0
PERF_FIXTURES = Path("tests/fixtures/perf")
PERF_BASELINE_DOC = Path("docs/perf-baseline.md")
REPO_PARENTS = 2


@dataclass(frozen=True, slots=True)
class Container:
    """
    The wired objects the entrypoints use. Later phases add fields.

    :ivar LLMProvider provider: The engine that answers chat requests.
    :ivar ModelRegistry registry: The catalog of models and their roles.
    :ivar ModelRuntime runtime: Which models the engine has and keeps loaded.
    :ivar HardwareDetector hardware: Reports the GPUs and RAM of the machine.
    :ivar ModelConfigSource model_config: Reads which models the engine is
        configured to serve, and their ttl.
    :ivar UrlProbe | None ui_probe: Asks a URL for its HTTP status (the
        doctor's Open WebUI check). None (the default) means not wired: the
        check is skipped, never a healthy PASS.
    :ivar TagSource | None image_tags: Reads the Compose `.env` values
        (the doctor's image-pinned check). None (the default) means not wired.
    :ivar FilesSource | None model_files: Lists the model files on disk (the
        doctor's model-files check). None (the default) means not wired.
    :ivar EnvSource | None compose_env: Reads the `.env` next to the
        llama-swap config (the doctor's models-folder check). None (the
        default) means not wired.
    :ivar ServedSource | None served_models: Reads the engine's
        `/v1/models` entries (the doctor's editor checks). None (the
        default) means not wired.
    :ivar DeepProbes | None deep_probes: Runs the deep editor probes
        (`doctor --deep`). None (the default) means not wired.
    :ivar EditorSource | None editor_source: The registry and shared
        settings the editor checks compare the entries with. None (the
        default) means the registry with empty shared settings.
    :ivar Callable[[Path, str], object] write_file: Replaces a file with
        the text, atomically (the bench CSV migration uses it).
    """

    provider: LLMProvider
    registry: ModelRegistry
    runtime: ModelRuntime
    hardware: HardwareDetector
    model_config: ModelConfigSource
    ui_probe: UrlProbe | None = None
    image_tags: TagSource | None = None
    model_files: FilesSource | None = None
    compose_env: EnvSource | None = None
    served_models: ServedSource | None = None
    editor_source: EditorSource | None = None
    deep_probes: DeepProbes | None = None
    write_file: Callable[[Path, str], object] = write_if_changed


def build_container(settings: Settings) -> Container:
    """
    Create the adapters the settings ask for and wire them together.

    :param Settings settings: The validated user settings.
    :returns: The container with every port wired.
    :rtype: Container
    """
    return Container(
        provider=build_provider(settings),
        registry=build_registry(settings),
        runtime=build_runtime(settings),
        hardware=build_hardware(settings),
        model_config=build_model_config_source(settings),
        ui_probe=build_ui_probe(settings),
        image_tags=build_image_tags(settings),
        model_files=build_model_files(settings),
        compose_env=build_compose_env(settings),
        served_models=build_served_models(settings),
        editor_source=build_editor_source(settings),
        deep_probes=build_deep_probes(settings),
    )


def build_provider(settings: Settings) -> LLMProvider:
    """
    Create the `LLMProvider` the settings ask for.

    :param Settings settings: Supplies `provider` and `base_url`.
    :returns: The HTTP provider for "openai_compat", else the fake.
    :rtype: LLMProvider
    """
    if settings.provider == "openai_compat":
        return OpenAICompatProvider(base_url=settings.base_url)
    return FakeLLMProvider(known_models=[FAKE_RUNTIME_MODEL_ID])


def build_registry(settings: Settings) -> ModelRegistry:
    """
    Create the `ModelRegistry` the settings ask for.

    :param Settings settings: Supplies `registry`, `models_file` and what
        `build_fake_registry` needs.
    :returns: The registry read from `models_file` for "yaml", else the
        single-model fake one.
    :rtype: ModelRegistry
    :raises ConfigError: If `registry` is "yaml" and the file is missing or
        invalid.
    """
    if settings.registry == "yaml":
        return YamlModelRegistry(settings.models_file)
    return build_fake_registry(settings)


def build_fake_registry(settings: Settings) -> ModelRegistry:
    """
    Build a registry with one model that covers every role.

    The model's alias is `settings.default_model`, so the configured default
    always resolves. Its runtime id is the fake id, unless a real server is
    used: llama-swap names a model by its alias, so the alias is the id.

    :param Settings settings: Supplies the alias and the provider choice.
    :returns: A registry with that single model.
    :rtype: ModelRegistry
    """
    uses_real_server = settings.provider == "openai_compat"
    runtime_id = (
        settings.default_model if uses_real_server else FAKE_RUNTIME_MODEL_ID
    )
    spec = ModelSpec(
        alias=settings.default_model,
        runtime_id=runtime_id,
        roles=frozenset(ModelRole),
        context_length=None,
    )
    return InMemoryRegistry([spec])


def build_runtime(settings: Settings) -> ModelRuntime:
    """
    Create the `ModelRuntime` the settings ask for.

    :param Settings settings: Supplies `runtime` and `base_url`.
    :returns: The llama-swap adapter for "llamaswap", else the fake.
    :rtype: ModelRuntime
    """
    if settings.runtime == "llamaswap":
        return LlamaSwapRuntime(base_url=settings.base_url)
    return FakeRuntime(available=[FAKE_RUNTIME_MODEL_ID])


def build_hardware(settings: Settings) -> HardwareDetector:
    """
    Create the `HardwareDetector` the settings ask for.

    :param Settings settings: Supplies `hardware`.
    :returns: The nvidia-smi detector for "nvidia-smi", else a fake that
        sees no GPU.
    :rtype: HardwareDetector
    """
    if settings.hardware == "nvidia-smi":
        return NvidiaSmiDetector()
    return FakeHardware(HardwareProfile((), 0))


def build_runtime_tools(settings: Settings) -> RuntimeTools:
    """
    Create what `crisol runtime` needs: the runtime and the hardware.

    :param Settings settings: Supplies `runtime`, `base_url`, `hardware`.
    :returns: The pair.
    :rtype: RuntimeTools
    """
    return RuntimeTools(build_runtime(settings), build_hardware(settings))


def build_model_config_source(settings: Settings) -> ModelConfigSource:
    """
    Create the `ModelConfigSource` the settings ask for.

    The reader is built even when the file does not exist: the error
    surfaces when `models()` is called, so `doctor` can report it.

    :param Settings settings: Supplies `runtime` and `llama_swap_config`.
    :returns: The llama-swap file reader for "llamaswap", else a fake that
        holds the fake model with a finite ttl.
    :rtype: ModelConfigSource
    """
    if settings.runtime == "llamaswap":
        return LlamaSwapConfigReader(settings.llama_swap_config)
    fake_ttl = timedelta(seconds=900)
    fake_model = ConfiguredModel(FAKE_RUNTIME_MODEL_ID, fake_ttl)
    return FakeModelConfigSource([fake_model])


def build_model_store(settings: Settings) -> ModelStore:
    """
    Create the `ModelStore` the settings ask for. There is no fallback.

    Building the hub store does not import `huggingface_hub`; if the library
    is missing, the first use raises an error with the install command.

    :param Settings settings: Supplies `model_download`, `models_dir` and
        `hf_token`.
    :returns: `HttpModelStore` for "http", `HubModelStore` for "hub", else
        the in-memory fake.
    :rtype: ModelStore
    """
    token = settings.hf_token
    secret = token.get_secret_value() if token else None
    if settings.model_download == "http":
        return HttpModelStore(settings.models_dir, token=secret)
    if settings.model_download == "hub":
        return HubModelStore(settings.models_dir, token=secret)
    return FakeModelStore()


def build_header_parser() -> HeaderParser:
    """
    Give the function that reads a GGUF header from a file's first bytes.

    It is a plain function, not an adapter, but it lives in the
    infrastructure layer, so entrypoints get it from here.

    :returns: `parse_gguf_head`.
    :rtype: HeaderParser
    """
    return parse_gguf_head


def build_model_catalog(settings: Settings) -> ModelCatalog:
    """
    Read the models and the shared settings the `model` commands show.

    :param Settings settings: Supplies `registry` and `models_file`.
    :returns: The models of `models_file` and its `shared` block for
        "yaml"; for the fake registry, its one model and empty shared
        settings.
    :rtype: ModelCatalog
    :raises ConfigError: If `registry` is "yaml" and the file is missing or
        invalid.
    """
    if settings.registry == "yaml":
        registry = YamlModelRegistry(settings.models_file)
        return ModelCatalog(registry.list(), registry.shared)
    return ModelCatalog(build_fake_registry(settings).list(), SharedSettings())


def build_safe_writer() -> SafeWriter:
    """
    Give the routine that edits a user's file safely.

    :returns: The safe write: backup, checked temp file, race guard and an
        atomic swap (see `infrastructure.files.safe_write`).
    :rtype: SafeWriter
    """
    return safe_write


def build_editors() -> Mapping[str, EditorIntegration]:
    """
    Give the editor integrations by name.

    :returns: The Continue and Copilot adapters, keyed by their `name`.
    :rtype: Mapping[str, EditorIntegration]
    """
    adapters: tuple[EditorIntegration, ...] = (
        ContinueIntegration(),
        CopilotIntegration(),
    )
    return {adapter.name: adapter for adapter in adapters}


def build_editor_source(settings: Settings) -> EditorSource:
    """
    Read the models and shared settings the editor configs are made from.

    :param Settings settings: Supplies `registry` and `models_file`.
    :returns: The registry and the shared settings of `models_file` for
        "yaml"; for the fake registry, its one model and empty shared
        settings.
    :rtype: EditorSource
    :raises ConfigError: If `registry` is "yaml" and the file is missing or
        invalid.
    """
    if settings.registry == "yaml":
        registry = YamlModelRegistry(settings.models_file)
        return EditorSource(registry, registry.shared)
    return EditorSource(build_fake_registry(settings), SharedSettings())


def build_edit_tools(settings: Settings) -> EditTools:
    """
    Wire the file work behind `model add` and `model set`.

    The tools read and write `models_file` (whatever `registry` is) and
    write `llama_swap_config`, validated inside the running container
    when there is one.

    :param Settings settings: Supplies `models_file` and
        `llama_swap_config`.
    :returns: The tools.
    :rtype: EditTools
    """
    path = settings.models_file

    def read_models() -> str:
        # newline="" keeps CRLF, which `join_lines` needs to see.
        with path.open(encoding="utf-8", newline="") as handle:
            return handle.read()

    def write_models(text: str) -> None:
        write_if_changed(path, text)

    return EditTools(
        read_text=read_models,
        parse=lambda text: parse_models_text(path, text),
        splice=splice_entry,
        write_config=build_config_writer(settings.llama_swap_config),
        write_models=write_models,
    )


def build_remove_tools(settings: Settings) -> RemoveTools:
    """
    Wire the work behind `model remove`.

    :param Settings settings: Supplies the edit tools, the runtime and
        the model store.
    :returns: The tools: the edit tools, the entry deleter, the loaded
        ids of the runtime, and the files of the store.
    :rtype: RemoveTools
    """
    store = build_model_store(settings)

    def file_names() -> tuple[str, ...]:
        return tuple(file.name for file in store.files())

    return RemoveTools(
        edit=build_edit_tools(settings),
        delete_entry=delete_entry,
        running_ids=build_running_ids(settings),
        file_names=file_names,
        remove_file=store.remove,
    )


def build_apply_tools(settings: Settings) -> ApplyTools:
    """
    Wire the work behind `model apply` and the check in `model list`.

    :param Settings settings: Supplies the edit tools, the runtime and
        `llama_swap_config`.
    :returns: The tools: the edit tools, a reader of the config file and
        the loaded ids of the runtime.
    :rtype: ApplyTools
    """
    path = settings.llama_swap_config

    def read_config() -> str | None:
        try:
            # newline="" keeps CRLF so the comparison is byte-exact.
            with path.open(encoding="utf-8", newline="") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    return ApplyTools(
        edit=build_edit_tools(settings),
        read_config=read_config,
        running_ids=build_running_ids(settings),
    )


def build_running_ids(settings: Settings) -> Callable[[], list[str]]:
    """
    Create the function that lists the ids loaded in the runtime.

    :param Settings settings: Supplies the runtime.
    :returns: A function that raises `ProviderError` when the runtime
        cannot be asked.
    :rtype: Callable[[], list[str]]
    """
    runtime = build_runtime(settings)

    def running_ids() -> list[str]:
        return [model.id for model in runtime.running()]

    return running_ids


def build_config_writer(live: Path) -> Callable[[str], ConfigWrite]:
    """
    Create the function that validates and writes the llama-swap config.

    :param Path live: The config file in use. The Compose file is the one
        next to it, so the check does not depend on the working directory.
    :returns: A function from the candidate text to what happened. It
        raises `ModelEditError` when llama-swap rejects the text; the file
        is then unchanged. It writes anyway when no container can check
        it (`allow_unvalidated`).
    :rtype: Callable[[str], ConfigWrite]
    """
    compose_file = live.with_name(COMPOSE_FILE_NAME)
    target = compose_target(compose_file, LLAMA_SWAP_SERVICE)

    def write(text: str) -> ConfigWrite:
        try:
            outcome = write_validated(live, text, target, run_captured)
        except ConfigInvalid as error:
            raise ModelEditError(
                f"llama-swap rejected the generated config: {error}. "
                "Nothing was changed"
            ) from error
        validated = outcome.validation is Validation.VALID
        return ConfigWrite(outcome.written, validated)

    return write


def build_ui_controller(compose_file: Path) -> UiController:
    """
    Create the `UiController` with the real docker, browser and probe.

    :param Path compose_file: The Compose file to drive.
    :returns: The controller.
    :rtype: UiController
    """
    return UiController(
        run=run_command,
        open_url=webbrowser.open,
        port_busy=lambda: port_in_use(UI_HOST, UI_PORT),
        compose_file=compose_file,
        file_exists=Path.is_file,
        capture=capture_stdout,
    )


def build_ui_readiness() -> UiReadiness:
    """
    Create the `UiReadiness` with the real HTTP probe and sleep.

    :returns: The readiness helper.
    :rtype: UiReadiness
    """
    return UiReadiness(probe=http_status, sleep=time.sleep)


def build_ui_probe(settings: Settings) -> UrlProbe | None:
    """
    Create the URL probe the settings ask for.

    :param Settings settings: Supplies `runtime`.
    :returns: The HTTP probe for "llamaswap", else None (not wired).
    :rtype: UrlProbe | None
    """
    if settings.runtime == "llamaswap":
        return http_status
    return None


def build_image_tags(settings: Settings) -> TagSource | None:
    """
    Create the reader of the Compose image tags the settings ask for.

    :param Settings settings: Supplies `runtime` and `llama_swap_config`.
    :returns: A reader of the `.env` next to the llama-swap config for
        "llamaswap", else None (not wired).
    :rtype: TagSource | None
    """
    return build_compose_env(settings)


def build_model_files(settings: Settings) -> FilesSource | None:
    """
    Create the lister of model files the settings ask for.

    :param Settings settings: Supplies `runtime` and the store settings.
    :returns: The store's `files` for "llamaswap", else None (not wired).
    :rtype: FilesSource | None
    """
    if settings.runtime == "llamaswap":
        return build_model_store(settings).files
    return None


def build_compose_env(settings: Settings) -> EnvSource | None:
    """
    Create the reader of the `.env` next to the llama-swap config.

    :param Settings settings: Supplies `runtime` and `llama_swap_config`.
    :returns: A reader of that `.env` for "llamaswap", else None (not
        wired).
    :rtype: EnvSource | None
    """
    if settings.runtime == "llamaswap":
        env_file = settings.llama_swap_config.with_name(".env")
        return lambda: read_env_file(env_file)
    return None


def build_served_models(settings: Settings) -> ServedSource | None:
    """
    Create the reader of the engine's `/v1/models` entries.

    :param Settings settings: Supplies `runtime` and `base_url`.
    :returns: A reader against `base_url` for "llamaswap", else None (not
        wired).
    :rtype: ServedSource | None
    """
    if settings.runtime == "llamaswap":
        base_url = settings.base_url
        return lambda: read_served_models(base_url)
    return None


def build_deep_probes(settings: Settings) -> DeepProbes | None:
    """
    Create the runner of the deep editor probes.

    :param Settings settings: Supplies `runtime` and `base_url`.
    :returns: The runner bound to `base_url` and the probe timeout for
        "llamaswap", else None (not wired).
    :rtype: DeepProbes | None
    """
    if settings.runtime == "llamaswap":
        return partial(
            run_deep_probes,
            settings.base_url,
            timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        )
    return None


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


def build_perf_tools(
    settings: Settings,
    entry: Callable[[Sequence[str], Mapping[str, str]], object],
) -> PerfTools:
    """
    Join the perf pieces into the tools `crisol perf` calls.

    :param Settings settings: Supplies the perf folder, the models and
        llama-swap files, the runtime, the provider and the hardware.
    :param Callable[[Sequence[str], Mapping[str, str]], object] entry:
        Runs a `crisol` command line in this process with some
        environment values added (the command group supplies it).
    :returns: The tools. Nothing is measured until a command calls them.
    :rtype: PerfTools
    """
    return assemble_perf_tools(build_perf_parts(settings, entry))


def build_perf_parts(
    settings: Settings,
    entry: Callable[[Sequence[str], Mapping[str, str]], object],
) -> PerfParts:
    """
    Build the adapters and files the perf tools need.

    :param Settings settings: The user settings.
    :param Callable[[Sequence[str], Mapping[str, str]], object] entry:
        Runs a `crisol` command line in this process.
    :returns: The parts.
    :rtype: PerfParts
    """
    root = find_repo_root()
    hardware = build_hardware(settings)
    runtime = build_runtime(settings)
    stack = StackTools(
        runtime,
        build_provider(settings),
        hardware,
        time.perf_counter,
        time.sleep,
    )
    return PerfParts(
        commands=ExecCommands(run_exec),
        stack=stack,
        guard=GpuGuard(max_foreign_mb=PERF_FOREIGN_GPU_MB),
        bench=BenchSetup(
            build_model_config_source(settings),
            lambda: load_bench_cases(settings.bench_prompts),
            None if settings.think else False,
        ),
        registry=build_registry(settings),
        default_model=settings.default_model,
        state_guard=FileStateGuard(
            (settings.models_file, settings.llama_swap_config)
        ),
        port_taken=lambda: port_in_use(UI_HOST, UI_PORT),
        peak_kb=run_peak_kb,
        gpu_blocker=partial(
            foreign_gpu_blocker,
            hardware,
            PERF_FOREIGN_GPU_MB,
            PERF_GPU_SETTLE_S,
            time.sleep,
            runtime,
        ),
        python=sys.executable,
        crisol_script=shutil.which("crisol") or "crisol",
        entry=entry,
        facts=build_perf_facts(settings, hardware, root or Path.cwd()),
        files=PerfFiles(
            settings.perf_dir / "perf.csv",
            settings.perf_dir / "profile.csv",
            None if root is None else root / PERF_BASELINE_DOC,
            PERF_FIXTURES if root is None else root / PERF_FIXTURES,
            write_if_changed,
        ),
    )


def find_repo_root() -> Path | None:
    """
    Find the source checkout this package runs from.

    :returns: The folder with `pyproject.toml` and `src/crisol` two
        levels above the package, or None when the package is installed
        somewhere else (then nothing can be written into a repository).
    :rtype: Path | None
    """
    root = Path(crisol.__file__).resolve().parents[REPO_PARENTS]
    found = (root / "pyproject.toml").is_file()
    return root if found and (root / "src" / "crisol").is_dir() else None


def build_perf_facts(
    settings: Settings,
    hardware: HardwareDetector,
    repo: Path,
) -> PerfFacts:
    """
    Create what every perf row records about where it was measured.

    Each fact is read once, the first time a row needs it.

    :param Settings settings: Supplies the llama-swap config folder.
    :param HardwareDetector hardware: Describes the machine.
    :param Path repo: The folder whose commit and state are recorded.
    :returns: The facts.
    :rtype: PerfFacts
    """
    env_file = settings.llama_swap_config.parent / ".env"

    def swap_build() -> str:
        values = read_env_file(env_file) or {}
        return values.get("LLAMA_SWAP_TAG", "")

    return PerfFacts(
        now=lambda: datetime.now(UTC),
        git_sha=cache(partial(read_git_sha, repo)),
        version=crisol.__version__,
        machine=cache(lambda: describe_machine(read_cpu_name(), hardware)),
        llama_swap_build=cache(swap_build),
        dirty=cache(partial(read_git_dirty, repo)),
    )
