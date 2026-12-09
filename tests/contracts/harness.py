"""What a contract test needs to know about one LLMProvider implementation.

Contract tests are written once and run against every implementation. Each
implementation describes itself with a `ProviderHarness`, and is listed in
`PROVIDER_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.ports import LLMProvider
from crisol.infrastructure.fakes import FakeLLMProvider


@dataclass(frozen=True, slots=True)
class ProviderHarness:
    """
    One implementation of `LLMProvider`, ready for the contract tests.

    :ivar LLMProvider provider: A working provider that can answer requests
        for `model`.
    :ivar str model: A model id that `provider` knows.
    :ivar str unknown_model: A model id that `provider` does not know.
    :ivar Callable[[], LLMProvider] make_unreachable: Builds a provider of
        the same kind whose server cannot be reached.
    """

    provider: LLMProvider
    model: str
    unknown_model: str
    make_unreachable: Callable[[], LLMProvider]


@dataclass(frozen=True, slots=True)
class ProviderFactory:
    """
    A named way to build a `ProviderHarness`.

    :ivar str name: Label shown in the test ids, for example "fake".
    :ivar Callable[[], ProviderHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs a real server, a GPU
        or Docker. Its tests get the `slow` marker.
    """

    name: str
    build: Callable[[], ProviderHarness]
    slow: bool = False


def build_fake_harness() -> ProviderHarness:
    """
    Describe FakeLLMProvider for the contract tests.

    :returns: A harness whose provider knows one model, and whose unreachable
        variant raises ProviderUnavailable on every call.
    :rtype: ProviderHarness
    """
    return ProviderHarness(
        provider=FakeLLMProvider(known_models=("fake-model",)),
        model="fake-model",
        unknown_model="not-a-model",
        make_unreachable=lambda: FakeLLMProvider(unavailable=True),
    )


PROVIDER_FACTORIES: list[ProviderFactory] = [
    ProviderFactory(name="fake", build=build_fake_harness),
]
"""Every implementation the contract suite runs against.

Add one entry when you add an `LLMProvider` implementation.
"""
