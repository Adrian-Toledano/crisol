"""Composition root: the only module that instantiates adapters.

Everything else receives ports. To add an engine, add a branch here and
nowhere else.

The file is ordered classes, then functions.
"""

from dataclasses import dataclass

from crisol.config.settings import Settings
from crisol.domain.models import ModelRole, ModelSpec
from crisol.domain.ports import LLMProvider, ModelRegistry, ModelRuntime
from crisol.infrastructure.fakes import (
    FakeLLMProvider,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

FAKE_RUNTIME_MODEL_ID = "fake-model"


@dataclass(frozen=True, slots=True)
class Container:
    """
    The wired objects the entrypoints use. Later phases add fields.

    :ivar LLMProvider provider: The engine that answers chat requests.
    :ivar ModelRegistry registry: The catalog of models and their roles.
    :ivar ModelRuntime runtime: Which models the engine has and keeps loaded.
    """

    provider: LLMProvider
    registry: ModelRegistry
    runtime: ModelRuntime


def build_container(settings: Settings) -> Container:
    """
    Create the adapters the settings ask for and wire them together.

    :param Settings settings: The validated user settings.
    :returns: The container with the provider, registry and runtime.
    :rtype: Container
    """
    return Container(
        provider=build_provider(settings),
        registry=build_registry(settings),
        runtime=build_runtime(settings),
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
