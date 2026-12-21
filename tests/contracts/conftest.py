"""Fixtures that run each contract test once per implementation.

Each fixture is built by `harness_fixture` from the list of factories of
its port; the name it is assigned to is the name tests ask for.
"""

from collections.abc import Iterator

import pytest

from tests.contracts.editor_harness import EDITOR_FACTORIES
from tests.contracts.factory import harness_fixture
from tests.contracts.hardware_harness import HARDWARE_FACTORIES
from tests.contracts.harness import PROVIDER_FACTORIES
from tests.contracts.live_server import (
    close_tracked_clients,
    unload_everything_quietly,
)
from tests.contracts.model_config_harness import MODEL_CONFIG_FACTORIES
from tests.contracts.model_registry_harness import REGISTRY_FACTORIES
from tests.contracts.model_store_harness import MODEL_STORE_FACTORIES
from tests.contracts.runtime_harness import RUNTIME_FACTORIES

harness = harness_fixture(PROVIDER_FACTORIES)
registry_harness = harness_fixture(REGISTRY_FACTORIES)
hardware_harness = harness_fixture(HARDWARE_FACTORIES)
runtime_harness = harness_fixture(RUNTIME_FACTORIES)
model_config_harness = harness_fixture(MODEL_CONFIG_FACTORIES)
harness_store = harness_fixture(MODEL_STORE_FACTORIES)
editor_harness = harness_fixture(EDITOR_FACTORIES)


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
