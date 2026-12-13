"""Domain errors.

Adapters translate the failures of their own libraries into these errors, so
the application layer never sees a raw `httpx` exception.
"""

from crisol.domain.models import ModelRole


class ProviderError(Exception):
    """
    Base class of every failure of an inference provider.

    Catch this to handle any provider failure without caring about the cause.
    """


class ProviderUnavailable(ProviderError):
    """
    The inference server cannot be reached or did not answer in time.
    """


class ModelNotFound(ProviderError):
    """
    The requested model is not known to the inference server.

    :ivar str model: The model id that was requested.
    """

    def __init__(self, model: str) -> None:
        """
        Build the error.

        :param str model: The model id that was requested.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(f"model not found: {model}")
        self.model = model


class InvalidRequest(ProviderError):
    """
    The server rejected the request as malformed or out of range.
    """


class NoModelForRole(Exception):
    """
    No registered model is meant for the requested role.

    :ivar ModelRole role: The role that has no model.
    """

    def __init__(self, role: ModelRole) -> None:
        """
        Build the error.

        :param ModelRole role: The role that has no model.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(f"no model for role: {role.value}")
        self.role = role


class ModelConfigError(Exception):
    """
    The engine's model configuration is missing or invalid.

    The message names the file, and the model when one is at fault.
    """
