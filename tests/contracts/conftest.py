"""Fixtures that run each contract test once per implementation."""

from collections.abc import Iterator

import pytest

from tests.contracts.editor_harness import (
    EDITOR_FACTORIES,
    EditorFactory,
    EditorHarness,
)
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
from tests.contracts.live_server import (
    close_tracked_clients,
    unload_everything_quietly,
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
from tests.contracts.model_store_harness import (
    MODEL_STORE_FACTORIES,
    ModelStoreFactory,
    ModelStoreHarness,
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
        | ModelStoreFactory
        | EditorFactory
    ),
) -> pytest.ParameterSet:
    """
    Turn a factory into a pytest parameter with a readable id and marks.

    :param ProviderFactory | RegistryFactory | HardwareFactory | RuntimeFactory
        | ModelConfigFactory | ModelStoreFactory | EditorFactory factory: The
        implementation to run against.
    :returns: A parameter whose id is the factory name, marked `slow` when the
        factory needs real infrastructure.
    :rtype: pytest.ParameterSet
    """
    marks = [pytest.mark.slow] if factory.slow else []
    return pytest.param(factory, id=factory.name, marks=marks)


@pytest.fixture(autouse=True)
def leave_the_live_server_unloaded(
    request: pytest.FixtureRequest,
) -> Iterator[None]:
    """
    After a `slow` test, close the live clients and unload the server.

    Tests that need the server load what they use, so the next run, or the
    user, finds the GPU free. Does nothing for tests that are not `slow`,
    and does nothing when the server is down.

    :param pytest.FixtureRequest request: Pytest's request object, used to
        read the test's marks.
    :returns: Nothing; it runs the test, then cleans up.
    :rtype: Iterator[None]
    """
    yield
    close_tracked_clients()
    if request.node.get_closest_marker("slow") is not None:
        unload_everything_quietly()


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


@pytest.fixture(params=[parametrize_factory(f) for f in MODEL_STORE_FACTORIES])
def harness_store(request: pytest.FixtureRequest) -> ModelStoreHarness:
    """
    A fresh harness for each implementation in MODEL_STORE_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: ModelStoreHarness
    """
    factory: ModelStoreFactory = request.param
    return factory.build()


@pytest.fixture(params=[parametrize_factory(f) for f in EDITOR_FACTORIES])
def editor_harness(request: pytest.FixtureRequest) -> EditorHarness:
    """
    A fresh harness for each adapter in EDITOR_FACTORIES.

    :param pytest.FixtureRequest request: Pytest's request object, holding the
        current factory in `request.param`.
    :returns: The harness built by that factory.
    :rtype: EditorHarness
    """
    factory: EditorFactory = request.param
    return factory.build()
