"""Composition root: the only module that instantiates adapters.

Everything else receives ports. To add an engine, add a branch here and
nowhere else.

The file is ordered classes, then functions.
"""

import shutil
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path

import crisol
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
from crisol.application.model_apply import run_apply as run_apply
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
    find_base as find_base,
)
from crisol.application.model_pull import HeaderParser as HeaderParser
from crisol.application.model_remove import RemoveTools as RemoveTools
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
from crisol.application.runtime_control import RuntimeTools as RuntimeTools
from crisol.application.safe_write import SafeWriter as SafeWriter
from crisol.application.tuning.guard_items import (
    load_guard_items as load_guard_items,
)
from crisol.application.tuning.plan_service import (
    ExperimentSource as ExperimentSource,
)
from crisol.application.tuning.reload_check import (
    setting_in_force as setting_in_force,
)
from crisol.application.tuning.run_one import ReloadCheck as ReloadCheck
from crisol.application.tuning.run_one import RunDeps as RunDeps
from crisol.application.tuning.tools import TuneError as TuneError
from crisol.application.tuning.tools import TuneTools as TuneTools
from crisol.application.tuning.tune_parts import TuneParts as TuneParts
from crisol.application.tuning.tune_tools import build_tools as build_tools
from crisol.application.ui import (
    UI_HOST,
    UI_PORT,
)
from crisol.application.ui import (
    UiController as UiController,
)
from crisol.application.ui import (
    UiReadiness as UiReadiness,
)
from crisol.bootstrap.container import (
    Container as Container,
)
from crisol.bootstrap.container import (
    build_container as build_container,
)
from crisol.bootstrap.doctor_sources import (
    build_compose_env as build_compose_env,
)
from crisol.bootstrap.doctor_sources import (
    build_deep_probes as build_deep_probes,
)
from crisol.bootstrap.doctor_sources import (
    build_image_tags as build_image_tags,
)
from crisol.bootstrap.doctor_sources import (
    build_model_files as build_model_files,
)
from crisol.bootstrap.doctor_sources import (
    build_served_models as build_served_models,
)
from crisol.bootstrap.doctor_sources import (
    build_ui_probe as build_ui_probe,
)
from crisol.bootstrap.models import (
    LLAMA_SWAP_SERVICE as LLAMA_SWAP_SERVICE,
)
from crisol.bootstrap.models import (
    build_apply_tools as build_apply_tools,
)
from crisol.bootstrap.models import (
    build_config_writer as build_config_writer,
)
from crisol.bootstrap.models import (
    build_edit_tools as build_edit_tools,
)
from crisol.bootstrap.models import (
    build_editor_source as build_editor_source,
)
from crisol.bootstrap.models import (
    build_editors as build_editors,
)
from crisol.bootstrap.models import (
    build_header_parser as build_header_parser,
)
from crisol.bootstrap.models import (
    build_model_catalog as build_model_catalog,
)
from crisol.bootstrap.models import (
    build_model_store as build_model_store,
)
from crisol.bootstrap.models import (
    build_remove_tools as build_remove_tools,
)
from crisol.bootstrap.models import (
    build_running_ids as build_running_ids,
)
from crisol.bootstrap.models import (
    build_safe_writer as build_safe_writer,
)
from crisol.bootstrap.ports import (
    FAKE_RUNTIME_MODEL_ID as FAKE_RUNTIME_MODEL_ID,
)
from crisol.bootstrap.ports import (
    build_fake_registry as build_fake_registry,
)
from crisol.bootstrap.ports import (
    build_hardware as build_hardware,
)
from crisol.bootstrap.ports import (
    build_model_config_source as build_model_config_source,
)
from crisol.bootstrap.ports import (
    build_provider as build_provider,
)
from crisol.bootstrap.ports import (
    build_registry as build_registry,
)
from crisol.bootstrap.ports import (
    build_runtime as build_runtime,
)
from crisol.bootstrap.runtime import (
    build_runtime_tools as build_runtime_tools,
)
from crisol.bootstrap.tune import (
    FALLBACK_CONTEXT as FALLBACK_CONTEXT,
)
from crisol.bootstrap.tune import (
    build_expected_context as build_expected_context,
)
from crisol.bootstrap.tune import (
    build_gpu_sensor as build_gpu_sensor,
)
from crisol.bootstrap.tune import (
    build_reload_check as build_reload_check,
)
from crisol.bootstrap.tune import (
    build_run_deps as build_run_deps,
)
from crisol.bootstrap.tune import (
    build_scratch_tools as build_scratch_tools,
)
from crisol.bootstrap.tune import (
    build_tune_parts as build_tune_parts,
)
from crisol.bootstrap.tune import (
    build_tune_tools as build_tune_tools,
)
from crisol.bootstrap.tune import (
    find_model as find_model,
)
from crisol.bootstrap.tune import (
    read_header as read_header,
)
from crisol.bootstrap.tune import (
    read_prompt as read_prompt,
)
from crisol.bootstrap.ui import (
    build_ui_controller as build_ui_controller,
)
from crisol.bootstrap.ui import (
    build_ui_readiness as build_ui_readiness,
)
from crisol.config.bench_cases import load_bench_cases
from crisol.config.experiment_file import load_experiment as load_experiment
from crisol.config.settings import ConfigError as ConfigError
from crisol.config.settings import Settings
from crisol.domain.errors import InvalidGguf as InvalidGguf
from crisol.domain.gguf import GgufHeader as GgufHeader
from crisol.domain.hardware import HardwareProfile as HardwareProfile
from crisol.domain.model_ids import ModelId as ModelId
from crisol.domain.models import (
    ConfiguredModel as ConfiguredModel,
)
from crisol.domain.models import (
    ModelRole as ModelRole,
)
from crisol.domain.models import (
    ModelSpec as ModelSpec,
)
from crisol.domain.models import (
    SharedSettings as SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration as EditorIntegration,
)
from crisol.domain.ports import (
    GpuSensor as GpuSensor,
)
from crisol.domain.ports import (
    HardwareDetector,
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
from crisol.domain.tuning import Experiment as Experiment
from crisol.domain.tuning import RunSetting as RunSetting
from crisol.infrastructure.compose.commands import (
    capture_stdout as capture_stdout,
)
from crisol.infrastructure.compose.commands import (
    port_in_use,
)
from crisol.infrastructure.compose.commands import (
    run_captured as run_captured,
)
from crisol.infrastructure.compose.commands import (
    run_command as run_command,
)
from crisol.infrastructure.compose.probes import http_status as http_status
from crisol.infrastructure.compose.probes import read_env_file
from crisol.infrastructure.editors.continue_editor import (
    ContinueIntegration as ContinueIntegration,
)
from crisol.infrastructure.editors.copilot_editor import (
    CopilotIntegration as CopilotIntegration,
)
from crisol.infrastructure.fakes import (
    FakeGpuSensor as FakeGpuSensor,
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
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.files.safe_write import safe_write as safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head as parse_gguf_head,
)
from crisol.infrastructure.gguf.reader import (
    read_gguf_header as read_gguf_header,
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
from crisol.infrastructure.llamaswap.server_state import (
    read_server_state as read_server_state,
)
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
from crisol.infrastructure.perf.system import (
    FileStateGuard,
    read_cpu_name,
    read_git_dirty,
    read_git_sha,
    run_exec,
    run_peak_kb,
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
from crisol.infrastructure.sensors.nvidia_smi_sensor import (
    NvidiaSmiSensor as NvidiaSmiSensor,
)

PERF_FOREIGN_GPU_MB = 1000
PERF_GPU_SETTLE_S = 2.0
PERF_FIXTURES = Path("tests/fixtures/perf")
PERF_BASELINE_DOC = Path("docs/perf-baseline.md")
REPO_PARENTS = 2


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
