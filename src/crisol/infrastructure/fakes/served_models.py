"""A model-list reader that returns entries given up front."""

from collections.abc import Iterable

from crisol.domain.errors import ProviderUnauthorized, ProviderUnavailable
from crisol.domain.models import ServedModel


class FakeServedModels:
    """
    A callable that plays `read_served_models` with fixed entries.

    Used by tests of the doctor checks, so no server is needed.
    """

    def __init__(
        self,
        entries: Iterable[ServedModel] = (),
        reachable: bool = True,
        unauthorized: bool = False,
    ) -> None:
        """
        Build the fake.

        :param Iterable[ServedModel] entries: What a call returns.
        :param bool reachable: False plays a server that is down.
        :param bool unauthorized: True plays a server that answers 401.
        :returns: Nothing.
        :rtype: None
        """
        self._entries = list(entries)
        self._reachable = reachable
        self._unauthorized = unauthorized

    def __call__(self) -> list[ServedModel]:
        """
        List the entries.

        :returns: A copy of the entries.
        :rtype: list[ServedModel]
        :raises ProviderUnavailable: If the fake is down.
        :raises ProviderUnauthorized: If the fake answers 401.
        """
        if self._unauthorized:
            raise ProviderUnauthorized("fake llama-swap refused the key")
        if not self._reachable:
            raise ProviderUnavailable("fake llama-swap is down")
        return list(self._entries)
