"""The container: every port the entrypoints use, wired.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.application.doctor.deep_checks import DeepProbes
from crisol.application.doctor.editor_checks import ServedSource
from crisol.application.doctor.model_checks import EnvSource, FilesSource
from crisol.application.doctor.ui_checks import (
    TagSource,
    UrlProbe,
)
from crisol.application.editor_entries import EditorSource
from crisol.application.model_apply import ApplyTools as ApplyTools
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
from crisol.application.model_pull import HeaderParser as HeaderParser
from crisol.application.runtime_control import RuntimeTools as RuntimeTools
from crisol.application.safe_write import SafeWriter as SafeWriter
from crisol.application.ui import (
    UiController as UiController,
)
from crisol.application.ui import (
    UiReadiness as UiReadiness,
)
from crisol.bootstrap.doctor_sources import (
    build_compose_env,
    build_deep_probes,
    build_image_tags,
    build_model_files,
    build_served_models,
    build_ui_probe,
)
from crisol.bootstrap.models import build_editor_source
from crisol.bootstrap.ports import (
    build_hardware,
    build_model_config_source,
    build_provider,
    build_registry,
    build_runtime,
)
from crisol.config.settings import Settings
from crisol.domain.hardware import HardwareProfile as HardwareProfile
from crisol.domain.models import (
    ConfiguredModel as ConfiguredModel,
)
from crisol.domain.models import (
    ModelRole as ModelRole,
)
from crisol.domain.models import (
    SharedSettings as SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration as EditorIntegration,
)
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
)
from crisol.domain.ports import (
    ModelStore as ModelStore,
)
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
