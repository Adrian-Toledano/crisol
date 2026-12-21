"""Wiring of the optional sources the doctor reads.

The file is ordered constants, then functions.
"""

from functools import partial

from crisol.application.doctor.deep_checks import DeepProbes
from crisol.application.doctor.editor_checks import ServedSource
from crisol.application.doctor.model_checks import EnvSource, FilesSource
from crisol.application.doctor.ui_checks import (
    TagSource,
    UrlProbe,
)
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
from crisol.bootstrap.models import build_model_store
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
from crisol.infrastructure.compose.probes import http_status, read_env_file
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
    DEFAULT_TIMEOUT_SECONDS,
    run_deep_probes,
)
from crisol.infrastructure.llamaswap.runtime import (
    LlamaSwapRuntime as LlamaSwapRuntime,
)
from crisol.infrastructure.llamaswap.served_models import read_served_models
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
