"""Contract tests for the ModelRegistry port (plan section 3, Since 0.1).

Each test states one invariant from the port docstring and runs against every
implementation in `REGISTRY_FACTORIES`.

The file is ordered functions, then tests.
"""

import pytest

from crisol.domain.errors import ModelNotFound, NoModelForRole
from crisol.domain.models import ModelRole
from tests.contracts.model_registry_harness import RegistryHarness

pytestmark = pytest.mark.contract


def test_list_is_not_empty_for_the_harness_registry(
    registry_harness: RegistryHarness,
) -> None:
    """
    The harness registry holds specs, so the other tests have something to do.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when list() has at least one spec.
    :rtype: None
    """
    assert len(registry_harness.registry.list()) >= 1


def test_aliases_are_unique(registry_harness: RegistryHarness) -> None:
    """
    No two specs in the registry share an alias.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when every alias appears once.
    :rtype: None
    """
    aliases = [spec.alias for spec in registry_harness.registry.list()]
    assert len(aliases) == len(set(aliases))


def test_get_returns_the_spec_with_that_alias(
    registry_harness: RegistryHarness,
) -> None:
    """
    get(alias) returns the listed spec that has that alias.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when get() matches every listed spec.
    :rtype: None
    """
    registry = registry_harness.registry
    for spec in registry.list():
        assert registry.get(spec.alias) == spec


def test_get_raises_model_not_found_for_an_unknown_alias(
    registry_harness: RegistryHarness,
) -> None:
    """
    get() reports an unknown alias as ModelNotFound and names it.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when ModelNotFound is raised for the alias.
    :rtype: None
    """
    unknown = registry_harness.unknown_alias
    with pytest.raises(ModelNotFound) as raised:
        registry_harness.registry.get(unknown)
    assert raised.value.model == unknown


def test_default_for_returns_a_spec_that_has_the_role(
    registry_harness: RegistryHarness,
) -> None:
    """
    default_for(role) returns a listed spec whose roles contain the role.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when each covered role has a matching default.
    :rtype: None
    """
    registry = registry_harness.registry
    specs = registry.list()
    covered_roles = {role for spec in specs for role in spec.roles}
    for role in covered_roles:
        default = registry.default_for(role)
        assert default in specs
        assert role in default.roles


def test_default_for_is_the_first_listed_spec_with_the_role(
    registry_harness: RegistryHarness,
) -> None:
    """
    The default is deterministic: the first spec in list() that has the role.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when each default is the first match in list().
    :rtype: None
    """
    registry = registry_harness.registry
    for role in ModelRole:
        matches = [spec for spec in registry.list() if role in spec.roles]
        if matches:
            assert registry.default_for(role) == matches[0]


def test_default_for_raises_when_no_spec_has_the_role(
    registry_harness: RegistryHarness,
) -> None:
    """
    default_for() reports an uncovered role as NoModelForRole and names it.

    :param RegistryHarness registry_harness: The implementation under test.
    :returns: Nothing. Passes when NoModelForRole is raised for the role.
    :rtype: None
    """
    role = registry_harness.uncovered_role
    with pytest.raises(NoModelForRole) as raised:
        registry_harness.registry.default_for(role)
    assert raised.value.role is role
