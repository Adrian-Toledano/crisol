"""What a contract test needs to know about one LLMProvider implementation.

Contract tests are written once and run against every implementation. Each
implementation describes itself with a `ProviderHarness`, and is listed in
`PROVIDER_FACTORIES` so the contract suite picks it up.

The file is ordered classes, then constants.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.ports import LLMProvider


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


PROVIDER_FACTORIES: list[ProviderFactory] = []
"""Every implementation the contract suite runs against.

Add one entry when you add an `LLMProvider` implementation.
"""
