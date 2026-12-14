"""Tests for InMemoryRegistry, the registry that holds specs in a list.

The contract suite (tests/contracts) checks that it obeys the ModelRegistry
port. These tests cover what is specific to it: how it is built.

The file is ordered constants, then tests.
"""

import pytest

import crisol.infrastructure.fakes
from crisol.domain.errors import NoModelForRole
from crisol.domain.models import ModelRole, ModelSpec
from crisol.infrastructure.fakes.registry import InMemoryRegistry

DENSE = ModelSpec(
    "qwen3-8b-q4_k_m", "qwen3-8b", frozenset({ModelRole.CHAT}), None
)
MOE = ModelSpec(
    "code-moe", "qwen3-30b", frozenset({ModelRole.CODE, ModelRole.CHAT}), None
)


def test_registry_lists_specs_in_the_order_they_were_given() -> None:
    """
    list() returns the specs in registration order.

    :returns: Nothing. Passes when the order matches the constructor input.
    :rtype: None
    """
    registry = InMemoryRegistry([MOE, DENSE])
    assert registry.list() == (MOE, DENSE)


def test_registry_rejects_two_specs_with_the_same_alias() -> None:
    """
    Aliases are unique, so a duplicate is refused when the registry is built.

    :returns: Nothing. Passes when ValueError names the repeated alias.
    :rtype: None
    """
    other = ModelSpec(
        "qwen3-8b-q4_k_m", "other-id", frozenset({ModelRole.CODE}), 1
    )
    with pytest.raises(ValueError, match="qwen3-8b-q4_k_m"):
        InMemoryRegistry([DENSE, other])


def test_default_for_a_role_is_the_first_spec_registered_with_it() -> None:
    """
    When two models share a role, the one registered first is the default.

    :returns: Nothing. Passes when the chat default is the first spec, not the
        second, even though both have the chat role.
    :rtype: None
    """
    registry = InMemoryRegistry([DENSE, MOE])
    assert registry.default_for(ModelRole.CHAT) is DENSE
    assert registry.default_for(ModelRole.CODE) is MOE


def test_an_empty_registry_has_no_default_for_any_role() -> None:
    """
    An empty registry is valid, and asking it for a default raises.

    :returns: Nothing. Passes when list() is empty and default_for raises
        NoModelForRole.
    :rtype: None
    """
    registry = InMemoryRegistry([])
    assert registry.list() == ()
    with pytest.raises(NoModelForRole):
        registry.default_for(ModelRole.CHAT)


def test_changing_the_input_list_does_not_change_the_registry() -> None:
    """
    The registry copies its input, so later edits by the caller have no effect.

    :returns: Nothing. Passes when list() still shows the original specs.
    :rtype: None
    """
    specs = [DENSE]
    registry = InMemoryRegistry(specs)
    specs.append(MOE)
    assert registry.list() == (DENSE,)


def test_registry_is_exported_from_the_fakes_package() -> None:
    """
    The fakes package re-exports InMemoryRegistry.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    assert "InMemoryRegistry" in crisol.infrastructure.fakes.__all__
    assert crisol.infrastructure.fakes.InMemoryRegistry is InMemoryRegistry
