"""A ModelConfigSource that returns models given up front."""

from collections.abc import Iterable

from crisol.domain.errors import ModelConfigError
from crisol.domain.models import ConfiguredModel


class FakeModelConfigSource:
    """
    A `ModelConfigSource` with a fixed list of models and no file.

    Used by tests and by `runtime: fake` demos, so no config file is needed.
    """

    def __init__(
        self,
        models: Iterable[ConfiguredModel] = (),
        readable: bool = True,
    ) -> None:
        """
        Build the fake.

        :param Iterable[ConfiguredModel] models: What models() returns.
        :param bool readable: False plays a source that is missing.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If two models share an id.
        """
        self._models = list(models)
        self._readable = readable
        ids = [model.id for model in self._models]
        if len(ids) != len(set(ids)):
            raise ValueError("model ids must be unique")

    def models(self) -> list[ConfiguredModel]:
        """
        List the configured models.

        :returns: A copy of the models.
        :rtype: list[ConfiguredModel]
        :raises ModelConfigError: If the fake plays a missing source.
        """
        if not self._readable:
            raise ModelConfigError("the fake model config is missing")
        return list(self._models)
