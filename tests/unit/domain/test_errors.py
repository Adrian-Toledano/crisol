"""Tests for the domain errors that every provider adapter must raise.

Adapters translate their library's failures into these errors, so callers
never see a raw `httpx` exception (plan section 3, LLMProvider invariants).

The file is ordered classes, then functions, then tests.
"""

import pytest

import crisol.domain
from crisol.domain.errors import (
    InvalidRequest,
    ModelConfigError,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)


def test_provider_error_is_an_exception() -> None:
    """
    The base provider error can be raised and caught like any exception.

    :returns: Nothing. Passes when the error is raised and caught as itself.
    :rtype: None
    """
    with pytest.raises(ProviderError, match="boom"):
        raise ProviderError("boom")


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ProviderUnavailable("down"), id="unavailable"),
        pytest.param(ModelNotFound("qwen"), id="model-not-found"),
        pytest.param(InvalidRequest("bad"), id="invalid-request"),
    ],
)
def test_specific_errors_can_be_caught_as_provider_error(
    error: Exception,
) -> None:
    """
    Callers that do not care about the cause catch ProviderError only.

    :param Exception error: One of the specific errors, supplied by the
        parametrize table.
    :returns: Nothing. Passes when raising it is caught as ProviderError.
    :rtype: None
    """
    with pytest.raises(ProviderError):
        raise error


def test_model_not_found_remembers_which_model_was_missing() -> None:
    """
    ModelNotFound keeps the model id and names it in its message.

    :returns: Nothing. Passes when the id is an attribute and in the text.
    :rtype: None
    """
    error = ModelNotFound("qwen3-8b")
    assert error.model == "qwen3-8b"
    assert "qwen3-8b" in str(error)


def test_unavailable_and_model_not_found_are_different_errors() -> None:
    """
    A server that is down is not the same failure as a missing model.

    :returns: Nothing. Passes when neither error is an instance of the other.
    :rtype: None
    """
    assert not isinstance(ProviderUnavailable("down"), ModelNotFound)
    assert not isinstance(ModelNotFound("qwen"), ProviderUnavailable)


def test_errors_are_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the errors as its public API.

    :returns: Nothing. Passes when each name is in `__all__` and importable.
    :rtype: None
    """
    names = [
        "InvalidRequest",
        "ModelNotFound",
        "ProviderError",
        "ProviderUnavailable",
    ]
    for name in names:
        assert name in crisol.domain.__all__
        assert hasattr(crisol.domain, name)


def test_model_config_error_is_not_a_provider_error() -> None:
    """
    A bad config file is not a provider failure, so handlers stay apart.

    :returns: Nothing. Passes when it is raised with its message and is
        not a ProviderError.
    :rtype: None
    """
    with pytest.raises(ModelConfigError, match="bad file"):
        raise ModelConfigError("bad file")
    assert not issubclass(ModelConfigError, ProviderError)
