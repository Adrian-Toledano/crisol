"""Model entities: project-level metadata about the models in use."""

from dataclasses import dataclass
from enum import StrEnum


class ModelRole(StrEnum):
    """
    A job a model is meant for.
    """

    CHAT = "chat"
    CODE = "code"
    CRITIC = "critic"


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """
    What the project knows about one model.

    :ivar str alias: The short name people use, unique in a registry. Not
        blank.
    :ivar str runtime_id: The id the inference server knows the model by. Not
        blank.
    :ivar frozenset[ModelRole] roles: The jobs the model is meant for. Not
        empty.
    :ivar int | None context_length: Tokens of context, at least 1, or None
        when unknown.
    """

    alias: str
    runtime_id: str
    roles: frozenset[ModelRole]
    context_length: int | None

    def __post_init__(self) -> None:
        """
        Validate the spec.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.alias.strip():
            raise ValueError("alias must not be blank")
        if not self.runtime_id.strip():
            raise ValueError("runtime_id must not be blank")
        if not self.roles:
            raise ValueError("roles must not be empty")
        if self.context_length is not None and self.context_length < 1:
            raise ValueError("context_length must be at least 1")
