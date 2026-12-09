"""A ModelRegistry that holds its specs in memory."""

from collections.abc import Iterable

from crisol.domain.errors import ModelNotFound, NoModelForRole
from crisol.domain.models import ModelRole, ModelSpec


class InMemoryRegistry:
    """
    A `ModelRegistry` built from a list of specs.

    Used by tests and by `--provider fake` demos.
    """

    def __init__(self, specs: Iterable[ModelSpec]) -> None:
        """
        Build the registry.

        :param Iterable[ModelSpec] specs: The models, in the order that
            decides each role's default. The iterable is copied.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If two specs share an alias.
        """
        self._specs = tuple(specs)
        seen: set[str] = set()
        for spec in self._specs:
            if spec.alias in seen:
                raise ValueError(f"duplicate alias: {spec.alias}")
            seen.add(spec.alias)

    def get(self, alias: str) -> ModelSpec:
        """
        Find a model by its alias.

        :param str alias: The alias to look up.
        :returns: The spec with that alias.
        :rtype: ModelSpec
        :raises ModelNotFound: If no spec has that alias.
        """
        for spec in self._specs:
            if spec.alias == alias:
                return spec
        raise ModelNotFound(alias)

    def list(self) -> tuple[ModelSpec, ...]:
        """
        List every registered model.

        :returns: The specs, in registration order.
        :rtype: tuple[ModelSpec, ...]
        """
        return self._specs

    def default_for(self, role: ModelRole) -> ModelSpec:
        """
        Find the default model for a job.

        :param ModelRole role: The job.
        :returns: The first registered spec whose roles contain `role`.
        :rtype: ModelSpec
        :raises NoModelForRole: If no spec has that role.
        """
        for spec in self._specs:
            if role in spec.roles:
                return spec
        raise NoModelForRole(role)
