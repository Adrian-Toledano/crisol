"""Model entities: project-level metadata about the models in use."""

from dataclasses import dataclass
from datetime import timedelta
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


@dataclass(frozen=True, slots=True)
class RunningModel:
    """
    A model that the inference engine currently has loaded.

    :ivar str id: The id the engine knows the model by. Not blank.
    :ivar str state: The engine's own word for its state, for example
        "ready". It is passed through, never interpreted.
    :ivar timedelta | None ttl: The idle time after which the engine
        unloads the model, or None when it never does (no ttl, or a ttl of
        zero). A never-unloading model makes `doctor` warn (ADR-0005). It is
        the configured value, not the time left. Never negative.
    """

    id: str
    state: str
    ttl: timedelta | None

    def __post_init__(self) -> None:
        """
        Validate the model.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.id.strip():
            raise ValueError("id must not be blank")
        if self.ttl is not None and self.ttl < timedelta(0):
            raise ValueError("ttl must not be negative")


@dataclass(frozen=True, slots=True)
class ConfiguredModel:
    """
    A model as the engine's configuration file declares it.

    :ivar str id: The id the engine knows the model by. Not blank.
    :ivar timedelta | None ttl: The EFFECTIVE idle time after which the
        engine unloads the model, once the engine's global default is
        applied, or None when the model never unloads. Never negative.
    :ivar str | None cmd: The launch command with the engine config's
        macros already expanded, or None when the source does not know it.
        Not blank when given. It is what the bench fingerprints (ADR-0020).
    """

    id: str
    ttl: timedelta | None
    cmd: str | None = None

    def __post_init__(self) -> None:
        """
        Validate the model.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.id.strip():
            raise ValueError("id must not be blank")
        if self.ttl is not None and self.ttl < timedelta(0):
            raise ValueError("ttl must not be negative")
        if self.cmd is not None and not self.cmd.strip():
            raise ValueError("cmd must not be blank")
