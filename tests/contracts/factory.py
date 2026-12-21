"""One generic factory for every contract harness.

A port's contract tests run against several implementations. Each
implementation is a `Factory` of that port's harness; a list of factories
becomes a pytest fixture with `harness_fixture`.

The file is ordered classes, then functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pytest


@dataclass(frozen=True, slots=True)
class Factory[HarnessT]:
    """
    A named way to build a harness.

    :ivar str name: Label shown in the test ids, for example "fake".
    :ivar Callable[[], HarnessT] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real infrastructure
        (a server, a GPU, Docker). Its tests get the `slow` marker.
    """

    name: str
    build: Callable[[], HarnessT]
    slow: bool = False


def harness_fixture[HarnessT](
    factories: Sequence[Factory[HarnessT]],
) -> Callable[[pytest.FixtureRequest], HarnessT]:
    """
    Make a fixture that builds a fresh harness for each factory.

    Assign the result to the fixture's name at module level, for example
    `registry_harness = harness_fixture(REGISTRY_FACTORIES)`.

    :param Sequence[Factory[HarnessT]] factories: The implementations to
        run against.
    :returns: A fixture, parametrized with one readable id per factory and
        marked `slow` where the factory is.
    :rtype: Callable[[pytest.FixtureRequest], HarnessT]
    """

    def build(request: pytest.FixtureRequest) -> HarnessT:
        factory: Factory[HarnessT] = request.param
        return factory.build()

    params = [factory_param(factory) for factory in factories]
    fixture: Callable[[pytest.FixtureRequest], HarnessT] = pytest.fixture(
        params=params
    )(build)
    return fixture


def factory_param[HarnessT](
    factory: Factory[HarnessT],
) -> pytest.ParameterSet:
    """
    Turn a factory into a pytest parameter with a readable id and marks.

    :param Factory[HarnessT] factory: The implementation to run against.
    :returns: A parameter whose id is the factory name, marked `slow` when
        the factory needs real infrastructure.
    :rtype: pytest.ParameterSet
    """
    marks = [pytest.mark.slow] if factory.slow else []
    return pytest.param(factory, id=factory.name, marks=marks)
