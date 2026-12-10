"""Turns an HTTP error reply into the domain's provider errors.

Servers word their errors differently: OpenAI sends a 404 with a
`model_not_found` code, llama-swap sends a 400 with a plain message. This
module is where those differences end; callers only see domain errors.

The file is ordered constants, then functions (callers before helpers).
"""

import json
from collections.abc import Mapping
from typing import Any

import httpx

from crisol.domain.errors import (
    InvalidRequest,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)

MODEL_NOT_FOUND_CODE = "model_not_found"
MODEL_MISSING_PHRASES = (
    "not found",
    "does not exist",
    "could not find",
    "unknown",
    "no such",
)
UNAVAILABLE_STATUSES = (502, 503, 504)
MAX_MESSAGE_LENGTH = 200


def error_from_response(response: httpx.Response, model: str) -> ProviderError:
    """
    Choose the domain error that describes an error reply.

    :param httpx.Response response: A reply whose status is an error and
        whose body has been read.
    :param str model: The model that was requested.
    :returns: `ModelNotFound` when the server says the model is unknown,
        `ProviderUnavailable` for 502, 503 and 504, `InvalidRequest` for
        other 4xx, and a plain `ProviderError` for the rest.
    :rtype: ProviderError
    """
    code, message = read_error_details(response)
    status = response.status_code
    if status in (400, 404, 422) and says_model_is_unknown(code, message):
        return ModelNotFound(model)
    if status == 404:
        return ProviderError(
            f"404 from the server: {message}. Check base_url (it usually "
            "ends with /v1)."
        )
    if status in UNAVAILABLE_STATUSES:
        return ProviderUnavailable(f"server unavailable ({status}): {message}")
    if 400 <= status < 500:
        return InvalidRequest(f"request refused ({status}): {message}")
    return ProviderError(f"server error ({status}): {message}")


def read_error_details(response: httpx.Response) -> tuple[str | None, str]:
    """
    Read the error code and message from an error reply.

    Handles `{"error": {"message": ..., "code": ...}}`, `{"error": "text"}`
    and bodies that are not JSON.

    :param httpx.Response response: A reply whose body has been read.
    :returns: The code (None when absent) and a message, cut to a sensible
        length. The message is never empty.
    :rtype: tuple[str | None, str]
    """
    text = response.text.strip()
    try:
        error = json.loads(text).get("error")
    except (json.JSONDecodeError, AttributeError):
        error = None
    if isinstance(error, Mapping):
        return read_code(error), read_message(error, text)
    if isinstance(error, str):
        return None, error[:MAX_MESSAGE_LENGTH]
    return None, text[:MAX_MESSAGE_LENGTH] or response.reason_phrase


def read_code(error: Mapping[str, Any]) -> str | None:
    """
    Read the `code` of an error object.

    :param Mapping[str, Any] error: The `error` object of a reply.
    :returns: The code as text, or None when absent.
    :rtype: str | None
    """
    code = error.get("code")
    return None if code is None else str(code)


def read_message(error: Mapping[str, Any], fallback: str) -> str:
    """
    Read the `message` of an error object.

    :param Mapping[str, Any] error: The `error` object of a reply.
    :param str fallback: Text to use when the object has no message.
    :returns: The message, cut to a sensible length.
    :rtype: str
    """
    message = error.get("message")
    text = message if isinstance(message, str) else fallback
    return text[:MAX_MESSAGE_LENGTH]


def says_model_is_unknown(code: str | None, message: str) -> bool:
    """
    Tell whether an error reply means "that model does not exist".

    :param str | None code: The error code, if the server sent one.
    :param str message: The error message.
    :returns: True for the code `model_not_found`, or a message that
        mentions "model" together with a phrase such as "not found".
    :rtype: bool
    """
    if code == MODEL_NOT_FOUND_CODE:
        return True
    lowered = message.lower()
    mentions_model = "model" in lowered
    return mentions_model and any(p in lowered for p in MODEL_MISSING_PHRASES)
