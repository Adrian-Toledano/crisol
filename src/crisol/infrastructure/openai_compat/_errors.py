"""Turns an HTTP error reply into the domain's provider errors.

Servers word their errors differently: OpenAI sends a 404 with a
`model_not_found` code, llama-swap v280 sends a 404 with the message "no
router for requested model" (older versions sent a 400). This module is
where those differences end; callers only see domain errors.

The file is ordered constants, then functions (callers before helpers).
"""

import json
import re
from collections.abc import Mapping
from typing import Any, TypeGuard

import httpx

from crisol.domain.errors import (
    InvalidRequest,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)

MAX_MESSAGE_LENGTH = 200
CONTEXT_ERROR_TYPE = "exceed_context_size_error"
CONTEXT_ERROR_STATUS = 400


def error_from_response(response: httpx.Response, model: str) -> ProviderError:
    """
    Choose the domain error that describes an error reply.

    :param httpx.Response response: A reply whose status is an error and
        whose body has been read.
    :param str model: The model that was requested.
    :returns: `InvalidRequest` naming both sizes when a 400 from
        llama-server says the request exceeds the context,
        `ModelNotFound` when the server says the model is unknown,
        `ProviderUnavailable` for 502, 503 and 504, `InvalidRequest` for
        other 4xx, and a plain `ProviderError` for the rest.
    :rtype: ProviderError
    """
    overflow = read_context_overflow(response)
    if response.status_code == CONTEXT_ERROR_STATUS and overflow is not None:
        prompt_tokens, window = overflow
        return InvalidRequest(
            f"the request is larger than the model's context "
            f"({prompt_tokens} > {window} tokens); use a model or preset "
            "with a larger context"
        )
    code, message = read_error_details(response)
    status = response.status_code
    if status in (400, 404, 422) and says_model_is_unknown(code, message):
        return ModelNotFound(model)
    if status == 404:
        return ProviderError(
            f"404 from the server: {message}. Check base_url (it usually "
            "ends with /v1)."
        )
    if status in (502, 503, 504):
        return ProviderUnavailable(f"server unavailable ({status}): {message}")
    if 400 <= status < 500:
        return InvalidRequest(f"request refused ({status}): {message}")
    return ProviderError(f"server error ({status}): {message}")


def read_context_overflow(
    response: httpx.Response,
) -> tuple[int, int] | None:
    """
    Read the sizes of a llama-server "request exceeds the context" reply.

    The body is `{"error": {"type": "exceed_context_size_error",
    "n_prompt_tokens": N, "n_ctx": M, ...}}`.

    :param httpx.Response response: A reply whose body has been read.
    :returns: The prompt tokens and the window, or None when the reply is
        anything else or lacks either number.
    :rtype: tuple[int, int] | None
    """
    try:
        error = json.loads(response.text).get("error")
    except (json.JSONDecodeError, AttributeError):
        return None
    if not isinstance(error, Mapping):
        return None
    if error.get("type") != CONTEXT_ERROR_TYPE:
        return None
    prompt_tokens = error.get("n_prompt_tokens")
    window = error.get("n_ctx")
    if is_count(prompt_tokens) and is_count(window):
        return prompt_tokens, window
    return None


def is_count(value: object) -> TypeGuard[int]:
    """
    Tell whether a JSON value is a whole number (a boolean is not).

    :param object value: The decoded JSON value.
    :returns: True for an int that is not a bool.
    :rtype: bool
    """
    return isinstance(value, int) and not isinstance(value, bool)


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

    Matches the code `model_not_found`, or a message that says the model
    itself is missing, such as "The model `x` does not exist" (OpenAI) or
    "could not find real modelID for x" or "no router for requested model"
    (llama-swap; the second is what v280 answers, with a 404). A message
    that merely mentions a model, such as "unknown parameter for model x",
    does not match.

    :param str | None code: The error code, if the server sent one.
    :param str message: The error message.
    :returns: True when the server says the model is unknown.
    :rtype: bool
    """
    if code == "model_not_found":
        return True
    named_model_missing = (
        r"model\s+[`'\"]?[\w./:-]+[`'\"]?\s+(is\s+)?"
        r"(not found|does not exist)"
    )
    unnamed_model_missing = r"model\s+(is\s+)?not found"
    llama_swap_wording = r"could not find real modelid"
    llama_swap_v280_wording = r"no router for requested model"
    pattern = "|".join(
        (
            named_model_missing,
            unnamed_model_missing,
            llama_swap_wording,
            llama_swap_v280_wording,
        )
    )
    return re.search(pattern, message.lower()) is not None
