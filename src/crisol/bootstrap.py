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


def refuse_engine_not_built_yet(setting: str, value: str) -> ConfigError:
    """
    Make the error for a setting whose adapter does not exist yet.

    :param str setting: The setting name, for example "provider".
    :param str value: The unavailable value, for example "openai_compat".
    :returns: A ConfigError naming the setting and the value.
    :rtype: ConfigError
    """
    return ConfigError(
        f"{setting}: '{value}' is not available yet. "
        f"Use '{setting}: fake' until its adapter is built (Phase 1)."
    )


def build_fake_registry(settings: Settings) -> ModelRegistry:
    """
    Build a registry with one model that covers every role.

    :param Settings settings: Supplies the alias of the model.
    :returns: A registry whose only entry has `settings.default_model` as
        its alias, so the configured default always resolves.
    :rtype: ModelRegistry
    """
    spec = ModelSpec(
        alias=settings.default_model,
        runtime_id=FAKE_RUNTIME_MODEL_ID,
        roles=frozenset(ModelRole),
        context_length=None,
    )
    return InMemoryRegistry([spec])


def build_container(settings: Settings) -> Container:
    """
    Create the adapters the settings ask for and wire them together.

    :param Settings settings: The validated user settings.
    :returns: The container with the provider and the registry.
    :rtype: Container
    :raises ConfigError: If `provider` or `runtime` names an engine whose
        adapter does not exist yet.
    """
    if settings.provider != "fake":
        raise refuse_engine_not_built_yet("provider", settings.provider)
    if settings.runtime != "fake":
        raise refuse_engine_not_built_yet("runtime", settings.runtime)
    provider = FakeLLMProvider(known_models=[FAKE_RUNTIME_MODEL_ID])
    return Container(provider=provider, registry=build_fake_registry(settings))
