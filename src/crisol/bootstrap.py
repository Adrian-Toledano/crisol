"""Composition root: the only module that instantiates adapters.

Everything else receives ports. To add an engine, add a branch here and
nowhere else.

The file is ordered classes, then functions.
"""

import webbrowser
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from crisol.application.doctor.ui_checks import TagSource, UrlProbe
from crisol.application.ui import UI_HOST, UI_PORT, UiController
from crisol.config.settings import Settings
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import ConfiguredModel, ModelRole, ModelSpec
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
)
from crisol.infrastructure.compose.commands import port_in_use, run_command
from crisol.infrastructure.compose.probes import http_status, read_env_file
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
    RecordingProbe,
    fake_pinned_tags,
)
from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

FAKE_RUNTIME_MODEL_ID = "fake-model"
# Relative to the working directory, like the Compose file of `crisol ui`.
RUNTIME_ENV_FILE = Path("deploy/runtime/.env")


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
    :ivar UrlProbe ui_probe: Asks a URL for its HTTP status (the doctor's
        Open WebUI check). The default answers 200 and makes no request.
    :ivar TagSource image_tags: Reads the Compose `.env` values (the
        doctor's image-pinned check). The default gives pinned fake tags.
    """

    provider: LLMProvider
    registry: ModelRegistry
    runtime: ModelRuntime
    hardware: HardwareDetector
    model_config: ModelConfigSource
    ui_probe: UrlProbe = field(default_factory=RecordingProbe)
    image_tags: TagSource = fake_pinned_tags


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
    )


def build_ui_probe(settings: Settings) -> UrlProbe:
    """
    Create the URL probe the settings ask for.

    :param Settings settings: Supplies `runtime`.
    :returns: The HTTP probe for "llamaswap", else a fake that answers 200.
    :rtype: UrlProbe
    """
    if settings.runtime == "llamaswap":
        return http_status
    return RecordingProbe()


def build_image_tags(settings: Settings) -> TagSource:
    """
    Create the reader of the Compose image tags the settings ask for.

    :param Settings settings: Supplies `runtime`.
    :returns: A reader of `deploy/runtime/.env` for "llamaswap", else a
        fake that gives pinned tags.
    :rtype: TagSource
    """
    if settings.runtime == "llamaswap":
        return lambda: read_env_file(RUNTIME_ENV_FILE)
    return fake_pinned_tags
