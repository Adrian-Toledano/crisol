"""Tests for the composition root, the only place that builds adapters.

In Phase 0 only the fake engines exist, so asking for a real one must fail
with a clear message instead of a crash deeper in the program.

The file is ordered functions, then tests.
"""

import dataclasses

import pytest

from crisol.bootstrap import Container, build_container
from crisol.config.settings import ConfigError, Settings
from crisol.domain.chat import ChatRequest, ChatResult, Message, Role
from crisol.domain.models import ModelRole
from crisol.domain.ports import LLMProvider, ModelRegistry


def build_default_container() -> Container:
    """
    Build the container from the default settings (all fakes).

    :returns: The container `build_container` makes for `Settings()`.
    :rtype: Container
    """
    return build_container(Settings())


def test_default_settings_build_a_container_of_ports() -> None:
    """
    The container holds objects that satisfy the domain ports.

    :returns: Nothing. Passes when provider and registry match their ports.
    :rtype: None
    """
    container = build_default_container()
    assert isinstance(container.provider, LLMProvider)
    assert isinstance(container.registry, ModelRegistry)


def test_registry_contains_the_configured_default_model() -> None:
    """
    The alias named in `default_model` resolves in the registry it builds.

    :returns: Nothing. Passes when `get` returns a spec with that alias.
    :rtype: None
    """
    settings = Settings(default_model="my-alias")
    container = build_container(settings)
    assert container.registry.get("my-alias").alias == "my-alias"


@pytest.mark.parametrize("role", list(ModelRole))
def test_every_role_has_a_default_model(role: ModelRole) -> None:
    """
    With the fakes, each role resolves, so later phases can ask for any.

    :param ModelRole role: One role, supplied by the parametrize table.
    :returns: Nothing. Passes when `default_for` returns a spec.
    :rtype: None
    """
    container = build_default_container()
    assert role in container.registry.default_for(role).roles


def test_provider_answers_for_the_registry_default_model() -> None:
    """
    The provider knows the model id the registry hands out.

    The registry and the provider are built separately, so this guards
    against them disagreeing about the id.

    :returns: Nothing. Passes when chat() returns a ChatResult, not an error.
    :rtype: None
    """
    container = build_default_container()
    spec = container.registry.get(Settings().default_model)
    request = ChatRequest(
        model=spec.runtime_id, messages=(Message(Role.USER, "hi"),)
    )
    assert isinstance(container.provider.chat(request), ChatResult)


def test_real_provider_is_refused_until_it_exists() -> None:
    """
    `openai_compat` is a valid setting, but its adapter arrives in Phase 1.

    :returns: Nothing. Passes when ConfigError names the unavailable value.
    :rtype: None
    """
    with pytest.raises(ConfigError, match="openai_compat"):
        build_container(Settings(provider="openai_compat"))


def test_real_runtime_is_refused_until_it_exists() -> None:
    """
    `llamaswap` is a valid setting, but its adapter arrives in Phase 1.

    :returns: Nothing. Passes when ConfigError names the unavailable value.
    :rtype: None
    """
    with pytest.raises(ConfigError, match="llamaswap"):
        build_container(Settings(runtime="llamaswap"))


def test_container_cannot_be_modified_after_creation() -> None:
    """
    The container is frozen, so wiring cannot change after startup.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    container = build_default_container()
    with pytest.raises(dataclasses.FrozenInstanceError):
        container.provider = container.provider  # type: ignore[misc]
