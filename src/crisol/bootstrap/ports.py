"""Port choosers: the adapter or fake each setting asks for.

The file is ordered constants, then functions.
"""

from datetime import timedelta

from crisol.config.settings import Settings
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
)
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
)
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

FAKE_RUNTIME_MODEL_ID = "fake-model"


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

    :param Settings settings: Supplies `hardware` and `backend`.
    :returns: The nvidia-smi detector for "nvidia-smi" (told not to look
        for a GPU when `backend` is "cpu"), else a fake that sees no GPU.
    :rtype: HardwareDetector
    """
    if settings.hardware == "nvidia-smi":
        return NvidiaSmiDetector(use_gpu=settings.backend != "cpu")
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
