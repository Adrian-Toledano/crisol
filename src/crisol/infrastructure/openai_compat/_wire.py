"""Mapping between domain objects and OpenAI-style JSON.

These functions are pure: dictionaries in, dictionaries or domain objects
out, no network. llama-server (behind llama-swap) adds a non-standard
`timings` object to its replies; it is read here and nowhere else.

The file is ordered constants, then functions.
"""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from crisol.domain.chat import (
    ChatRequest,
    ChatResult,
    Message,
    Role,
    Timings,
    Usage,
)
from crisol.domain.errors import ProviderError


def is_number(value: object) -> bool:
    """
    Tell whether a JSON value is a number (a bool is not one).

    :param object value: Any value decoded from JSON.
    :returns: True for an int or float that is not a bool.
    :rtype: bool
    """
    return isinstance(value, int | float) and not isinstance(value, bool)


def is_count(value: object) -> bool:
    """
    Tell whether a JSON value is a whole number (a bool is not one).

    :param object value: Any value decoded from JSON.
    :returns: True for an int that is not a bool.
    :rtype: bool
    """
    return isinstance(value, int) and not isinstance(value, bool)


def build_request_body(request: ChatRequest, stream: bool) -> dict[str, Any]:
    """
    Build the JSON body of a chat completion request.

    Options that are None are left out so the server uses its own default.
    Zero is kept: it is a real value, not "unset".

    :param ChatRequest request: The conversation, model and options.
    :param bool stream: True to ask for a streamed reply. Streamed requests
        also ask the server to report token usage in the last event.
    :returns: A dictionary that holds only JSON types.
    :rtype: dict[str, Any]
    """
    body: dict[str, Any] = {
        "model": request.model,
        "messages": [
            {"role": message.role.value, "content": message.content}
            for message in request.messages
        ],
        "stream": stream,
    }
    options = request.options
    optional = {
        "temperature": options.temperature,
        "top_p": options.top_p,
        "max_tokens": options.max_tokens,
        "seed": options.seed,
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    if options.stop:
        body["stop"] = list(options.stop)
    if stream:
        body["stream_options"] = {"include_usage": True}
    return body


def parse_usage(payload: object) -> Usage | None:
    """
    Read token counts from a reply's `usage` object.

    :param object payload: The `usage` value of a reply, or None.
    :returns: The counts, or None when the object is absent or lacks either
        count.
    :rtype: Usage | None
    :raises ProviderError: If the object is present but malformed: not a
        mapping, counts that are not whole numbers, or negative counts.
    """
    if payload is None:
        return None
    if not isinstance(payload, Mapping):
        raise ProviderError("malformed usage: expected an object")
    prompt = payload.get("prompt_tokens")
    completion = payload.get("completion_tokens")
    if prompt is None or completion is None:
        return None
    if not (is_count(prompt) and is_count(completion)):
        raise ProviderError("malformed usage: counts must be integers")
    try:
        return Usage(prompt_tokens=prompt, completion_tokens=completion)
    except ValueError as error:
        raise ProviderError(f"malformed usage: {error}") from error


def read_optional_number(payload: Mapping[str, Any], key: str) -> float | None:
    """
    Read a number from a mapping, where a missing key means "unknown".

    :param Mapping[str, Any] payload: The `timings` object.
    :param str key: The key to read.
    :returns: The number, or None when the key is missing or null.
    :rtype: float | None
    :raises ProviderError: If the value is present but not a number.
    """
    value = payload.get(key)
    if value is None:
        return None
    if not is_number(value):
        raise ProviderError(f"malformed timings: {key} must be a number")
    return float(value)


def parse_timings(payload: object) -> Timings | None:
    """
    Read speeds from llama-server's `timings` object.

    Mapping: `prompt_per_second` is `prompt_tps`, `predicted_per_second` is
    `gen_tps`, and `prompt_ms` (the time spent on the prompt) is `ttft`.

    :param object payload: The `timings` value of a reply, or None.
    :returns: The speeds, with None for each one the server left out, or
        None when it reported none of them.
    :rtype: Timings | None
    :raises ProviderError: If the object is present but malformed.
    """
    if payload is None:
        return None
    if not isinstance(payload, Mapping):
        raise ProviderError("malformed timings: expected an object")
    prompt_tps = read_optional_number(payload, "prompt_per_second")
    gen_tps = read_optional_number(payload, "predicted_per_second")
    prompt_ms = read_optional_number(payload, "prompt_ms")
    if prompt_tps is None and gen_tps is None and prompt_ms is None:
        return None
    ttft = None if prompt_ms is None else timedelta(milliseconds=prompt_ms)
    try:
        return Timings(prompt_tps=prompt_tps, gen_tps=gen_tps, ttft=ttft)
    except ValueError as error:
        raise ProviderError(f"malformed timings: {error}") from error


def read_first_choice(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """
    Return the first choice of a reply.

    :param Mapping[str, Any] payload: The decoded reply.
    :returns: The first element of `choices`.
    :rtype: Mapping[str, Any]
    :raises ProviderError: If `choices` is missing, empty or not a list of
        objects.
    """
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError("reply has no choices")
    first = choices[0]
    if not isinstance(first, Mapping):
        raise ProviderError("reply has a malformed choice")
    return first


def parse_chat_response(
    payload: Mapping[str, Any], fallback_model: str
) -> ChatResult:
    """
    Turn a non-streaming reply into a `ChatResult`.

    The role is always the assistant, whatever the reply says. `content:
    null` becomes an empty message.

    :param Mapping[str, Any] payload: The decoded JSON reply.
    :param str fallback_model: The model that was requested, used when the
        reply does not name one.
    :returns: The reply as a domain object.
    :rtype: ChatResult
    :raises ProviderError: If the reply has no readable assistant message, or
        its usage or timings are malformed.
    """
    choice = read_first_choice(payload)
    message = choice.get("message")
    if not isinstance(message, Mapping):
        raise ProviderError("reply choice has no message")
    content = message.get("content")
    if content is None:
        content = ""
    if not isinstance(content, str):
        raise ProviderError("reply message content is not text")
    model = payload.get("model")
    finish_reason = choice.get("finish_reason")
    return ChatResult(
        message=Message(Role.ASSISTANT, content),
        model=model
        if isinstance(model, str) and model.strip()
        else fallback_model,
        usage=parse_usage(payload.get("usage")),
        timings=parse_timings(payload.get("timings")),
        finish_reason=finish_reason
        if isinstance(finish_reason, str)
        else None,
    )
