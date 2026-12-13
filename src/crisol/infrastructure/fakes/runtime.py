"""A ModelRuntime that keeps its state in memory."""

from collections.abc import Iterable

from crisol.domain.errors import ModelNotFound, ProviderUnavailable
from crisol.domain.models import RunningModel


class FakeRuntime:
    """
    A `ModelRuntime` with a fixed list of models and no engine.

    Used by tests and by `--runtime fake` demos, so no GPU is needed.
    """

    def __init__(
        self,
        available: Iterable[str] = (),
        running: Iterable[RunningModel] = (),
        reachable: bool = True,
    ) -> None:
        """
        Build the fake.

        :param Iterable[str] available: The model ids it can serve.
        :param Iterable[RunningModel] running: The models loaded at the
            start.
        :param bool reachable: False plays an engine that is down.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a running model is not available.
        """
        self._available = list(available)
        self._running = list(running)
        self._reachable = reachable
        for model in self._running:
            if model.id not in self._available:
                raise ValueError(f"running but not available: {model.id}")

    def is_reachable(self) -> bool:
        """
        Tell whether the fake engine is up.

        :returns: The `reachable` flag.
        :rtype: bool
        """
        return self._reachable

    def available(self) -> list[str]:
        """
        List the model ids.

        :returns: A copy of the available ids.
        :rtype: list[str]
        :raises ProviderUnavailable: If the fake is down.
        """
        self._require_reachable()
        return list(self._available)

    def running(self) -> list[RunningModel]:
        """
        List the loaded models.

        :returns: A copy of the running models.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: If the fake is down.
        """
        self._require_reachable()
        return list(self._running)

    def unload(self, model_id: str) -> None:
        """
        Unload one model.

        :param str model_id: The id to unload.
        :returns: Nothing.
        :rtype: None
        :raises ModelNotFound: If the id is not available.
        :raises ProviderUnavailable: If the fake is down.
        """
        self._require_reachable()
        if model_id not in self._available:
            raise ModelNotFound(model_id)
        self._running = [m for m in self._running if m.id != model_id]

    def unload_all(self) -> None:
        """
        Unload every model.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the fake is down.
        """
        self._require_reachable()
        self._running = []

    def _require_reachable(self) -> None:
        """
        Fail the way a real runtime does when the engine is down.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the fake is down.
        """
        if not self._reachable:
            raise ProviderUnavailable("the fake runtime is down")
