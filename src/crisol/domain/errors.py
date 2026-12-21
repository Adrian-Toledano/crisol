"""Domain errors.

Adapters translate the failures of their own libraries into these errors, so
the application layer never sees a raw `httpx` exception.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crisol.domain.models import ModelRole


class ConfigError(Exception):
    """
    The configuration could not be loaded or is invalid.

    The message names the file, or the field, that is at fault.
    """


class ProviderError(Exception):
    """
    Base class of every failure of an inference provider.

    Catch this to handle any provider failure without caring about the cause.
    """


class ProviderUnavailable(ProviderError):
    """
    The inference server cannot be reached or did not answer in time.
    """


class ProviderUnauthorized(ProviderError):
    """
    The server refused the request for a missing or wrong key (HTTP 401).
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

    def __init__(self, role: "ModelRole") -> None:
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


class ModelStoreError(Exception):
    """
    Base class of every failure of a model store.

    Catch this to handle any store failure without caring about the cause.
    """


class SourceUnavailable(ModelStoreError):
    """
    The remote source cannot be reached or refused the request.
    """


class ModelFileNotFound(ModelStoreError):
    """
    No model file has the requested name in the store.

    :ivar str name: The file name that was requested.
    """

    def __init__(self, name: str) -> None:
        """
        Build the error.

        :param str name: The file name that was requested.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(f"model file not found: {name}")
        self.name = name


class ChecksumMismatch(ModelStoreError):
    """
    A downloaded file does not have the SHA-256 the source promised.

    :ivar str name: The file that failed verification.
    :ivar str expected: The SHA-256 the source gave.
    :ivar str actual: The SHA-256 of the downloaded bytes.
    """

    def __init__(self, name: str, expected: str, actual: str) -> None:
        """
        Build the error.

        :param str name: The file that failed verification.
        :param str expected: The SHA-256 the source gave.
        :param str actual: The SHA-256 of the downloaded bytes.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(
            f"checksum mismatch for {name}: expected {expected}, got {actual}"
        )
        self.name = name
        self.expected = expected
        self.actual = actual


class InvalidGguf(ModelStoreError):
    """
    A file is not a readable GGUF: bad magic, unsupported version, cut short
    or missing a required key.

    The message names the file.
    """


class TruncatedGguf(InvalidGguf):
    """
    A GGUF head ends before its metadata does, so more bytes are needed.

    Unlike its parent it does not say the file is malformed: the bytes seen
    are valid so far. A caller that read only the start of a file can fetch
    a longer head and try again.
    """
