"""Fixtures that run each contract test once per implementation."""

import pytest

from tests.contracts.hardware_harness import (
    HARDWARE_FACTORIES,
    HardwareFactory,
    HardwareHarness,
)
from tests.contracts.harness import (
    PROVIDER_FACTORIES,
    ProviderFactory,
    ProviderHarness,
)
from tests.contracts.model_config_harness import (
    MODEL_CONFIG_FACTORIES,
    ModelConfigFactory,
    ModelConfigHarness,
)
from tests.contracts.model_registry_harness import (
    REGISTRY_FACTORIES,
    RegistryFactory,
    RegistryHarness,
)
from tests.contracts.runtime_harness import (
    RUNTIME_FACTORIES,
    RuntimeFactory,
    RuntimeHarness,
)


def parametrize_factory(
    factory: (
        ProviderFactory
        | RegistryFactory
        | HardwareFactory
        | RuntimeFactory
        | ModelConfigFactory
    ),
) -> pytest.ParameterSet:
    """
    Turn a factory into a pytest parameter with a readable id and marks.

    :param ProviderFactory | RegistryFactory | HardwareFactory | RuntimeFactory
        | ModelConfigFactory factory: The implementation to run against.
    :returns: A parameter whose id is the factory name, marked `slow` when the
        factory needs real infrastructure.
    :rtype: pytest.ParameterSet
    """
    marks = [pytest.mark.slow] if factory.slow else []
    return pytest.param(factory, id=factory.name, marks=marks)


@pytest.fixture(
    params=[parametrize_factory(factory) for factory in PROVIDER_FACTORIES]
)
def harness(request: pytest.FixtureRequest) -> ProviderHarness:
    """
    A fresh harness for each implementation listed in PROVIDER_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: ProviderHarness
    """
    factory: ProviderFactory = request.param
    return factory.build()


@pytest.fixture(
    params=[parametrize_factory(factory) for factory in REGISTRY_FACTORIES]
)
def registry_harness(request: pytest.FixtureRequest) -> RegistryHarness:
    """
    A fresh harness for each implementation listed in REGISTRY_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: RegistryHarness
    """
    factory: RegistryFactory = request.param
    return factory.build()


@pytest.fixture(
    params=[parametrize_factory(factory) for factory in HARDWARE_FACTORIES]
)
def hardware_harness(request: pytest.FixtureRequest) -> HardwareHarness:
    """
    A fresh harness for each implementation listed in HARDWARE_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: HardwareHarness
    """
    factory: HardwareFactory = request.param
    return factory.build()


@pytest.fixture(
    params=[parametrize_factory(factory) for factory in RUNTIME_FACTORIES]
)
def runtime_harness(request: pytest.FixtureRequest) -> RuntimeHarness:
    """
    A fresh harness for each implementation listed in RUNTIME_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: RuntimeHarness
    """
    factory: RuntimeFactory = request.param
    return factory.build()


@pytest.fixture(
    params=[parametrize_factory(f) for f in MODEL_CONFIG_FACTORIES]
)
def model_config_harness(request: pytest.FixtureRequest) -> ModelConfigHarness:
    """
    A fresh harness for each implementation in MODEL_CONFIG_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: ModelConfigHarness
    """
    factory: ModelConfigFactory = request.param
    return factory.build()
