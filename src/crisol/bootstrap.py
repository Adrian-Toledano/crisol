"""Composition root: the only module that instantiates adapters.

Everything else receives ports. To add an engine, add a branch here and
nowhere else.

The file is ordered classes, then functions.
"""

from dataclasses import dataclass

from crisol.config.settings import ConfigError, Settings
from crisol.domain.models import ModelRole, ModelSpec
from crisol.domain.ports import LLMProvider, ModelRegistry
from crisol.infrastructure.fakes import FakeLLMProvider, InMemoryRegistry
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

FAKE_RUNTIME_MODEL_ID = "fake-model"


@dataclass(frozen=True, slots=True)
class Container:
    """
    The wired objects the entrypoints use. Later phases add fields.

    :ivar LLMProvider provider: The engine that answers chat requests.
    :ivar ModelRegistry registry: The catalog of models and their roles.
    """

    provider: LLMProvider
    registry: ModelRegistry


def build_container(settings: Settings) -> Container:
    """
    Create the adapters the settings ask for and wire them together.

    :param Settings settings: The validated user settings.
    :returns: The container with the provider and the registry.
    :rtype: Container
    :raises ConfigError: If `runtime` names an engine whose adapter does not
        exist yet.
    """
    if settings.runtime != "fake":
        raise refuse_engine_not_built_yet("runtime", settings.runtime)
    return Container(
        provider=build_provider(settings),
        registry=build_registry(settings),
    )


def refuse_engine_not_built_yet(setting: str, value: str) -> ConfigError:
    """
    Make the error for a setting whose adapter does not exist yet.

    :param str setting: The setting name, for example "runtime".
    :param str value: The unavailable value, for example "llamaswap".
    :returns: A ConfigError naming the setting and the value.
    :rtype: ConfigError
    """
    return ConfigError(
        f"{setting}: '{value}' is not available yet. "
        f"Use '{setting}: fake' until its adapter is built (Phase 1)."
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
