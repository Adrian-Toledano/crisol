"""Mapping between domain objects and OpenAI-style JSON.

These functions are pure: dictionaries in, dictionaries or domain objects
out, no network. llama-server (behind llama-swap) adds a non-standard
`timings` object to its replies; it is read here and nowhere else.

The file is ordered constants, then functions. Functions follow the stepdown
rule: each public function comes first, followed by the helpers it calls.
"""

import json
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, TypeGuard

from crisol.domain.chat import (
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    Timings,
    ToolCall,
    Usage,
)
from crisol.domain.errors import ProviderError


def build_request_body(request: ChatRequest, stream: bool) -> dict[str, Any]:
    """
    Build the JSON body of a chat completion request.

    :param ChatRequest request: The conversation, model and options.
        `cache_prompt: false` is sent only when the request turns the cache
        off; otherwise the key is left out and the server keeps its cache.
        `tools` is sent as the decoded JSON objects, and left out when
        empty.
    :param bool stream: True to ask for a streamed reply. Streamed requests
        also ask the server to report token usage in the last event.
    :returns: A dictionary that holds only JSON types.
    :rtype: dict[str, Any]
    """
    body: dict[str, Any] = {
        "model": request.model,
        "messages": [message_to_json(m) for m in request.messages],
        "stream": stream,
    }
    body.update(options_to_json(request.options))
    if not request.cache_prompt:
        body["cache_prompt"] = False
    if request.tools:
        body["tools"] = [json.loads(tool) for tool in request.tools]
    if stream:
        body["stream_options"] = {"include_usage": True}
    return body


def message_to_json(message: Message) -> dict[str, str]:
    """
    Write one message the way the OpenAI API expects it.

    :param Message message: The message to send.
    :returns: A dictionary with `role` (its OpenAI name) and `content`.
    :rtype: dict[str, str]
    """
    return {"role": message.role.value, "content": message.content}


def options_to_json(options: GenerationOptions) -> dict[str, Any]:
    """
    Write the sampling options that were set.

    Options that are None are left out so the server uses its own default.
    Zero is kept: it is a real value, not "unset".

    :param GenerationOptions options: The sampling options.
    :returns: Only the options that are set, under their OpenAI names. Stop
        strings are a list. The thinking switch goes under
        `chat_template_kwargs.enable_thinking`, the llama-server way.
    :rtype: dict[str, Any]
    """
    optional = {
        "temperature": options.temperature,
        "top_p": options.top_p,
        "max_tokens": options.max_tokens,
        "seed": options.seed,
    }
    written: dict[str, Any] = {
        k: v for k, v in optional.items() if v is not None
    }
    if options.stop:
        written["stop"] = list(options.stop)
    if options.think is not None:
        kwargs = {"enable_thinking": options.think}
        written["chat_template_kwargs"] = kwargs
    return written


def parse_chat_response(
    payload: Mapping[str, Any], fallback_model: str
) -> ChatResult:
    """
    Turn a non-streaming reply into a `ChatResult`.

    The role is always the assistant, whatever the reply says.

    :param Mapping[str, Any] payload: The decoded JSON reply.
    :param str fallback_model: The model that was requested, used when the
        reply does not name one.
    :returns: The reply as a domain object.
    :rtype: ChatResult
    :raises ProviderError: If the reply has no readable assistant message, or
        its usage or timings are malformed.
    """
    choice = read_first_choice(payload)
    return ChatResult(
        message=Message(Role.ASSISTANT, read_message_text(choice)),
        model=read_model_name(payload, fallback_model),
        usage=parse_usage(payload.get("usage")),
        timings=parse_timings(payload.get("timings")),
        finish_reason=read_finish_reason(choice),
        reasoning=read_message_reasoning(choice),
        tool_calls=read_message_tool_calls(choice),
    )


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


def read_message_text(choice: Mapping[str, Any]) -> str:
    """
    Read the reply text of a choice. `content: null` is an empty string.

    :param Mapping[str, Any] choice: One element of `choices`.
    :returns: The text of the assistant's message.
    :rtype: str
    :raises ProviderError: If the choice has no message or its content is
        not text.
    """
    message = choice.get("message")
    if not isinstance(message, Mapping):
        raise ProviderError("reply choice has no message")
    content = message.get("content")
    if content is None:
        return ""
    if not isinstance(content, str):
        raise ProviderError("reply message content is not text")
    return content


def read_message_reasoning(choice: Mapping[str, Any]) -> str:
    """
    Read the thinking text of a choice.

    llama-server sends it as `reasoning_content` beside `content`.

    :param Mapping[str, Any] choice: One element of `choices`.
    :returns: The reasoning, or "" when it is missing or null.
    :rtype: str
    :raises ProviderError: If the reasoning is present but not text.
    """
    message = choice.get("message")
    if not isinstance(message, Mapping):
        return ""
    reasoning = message.get("reasoning_content")
    if reasoning is None:
        return ""
    if not isinstance(reasoning, str):
        raise ProviderError("reply message reasoning is not text")
    return reasoning


def read_message_tool_calls(choice: Mapping[str, Any]) -> tuple[ToolCall, ...]:
    """
    Read the tool calls of a choice.

    :param Mapping[str, Any] choice: One element of `choices`.
    :returns: The calls in order, or an empty tuple when the key is missing
        or null.
    :rtype: tuple[ToolCall, ...]
    :raises ProviderError: If `tool_calls` is not a list of calls with a
        function name and text arguments.
    """
    message = choice.get("message")
    if not isinstance(message, Mapping):
        return ()
    calls = message.get("tool_calls")
    if calls is None:
        return ()
    if not isinstance(calls, list):
        raise ProviderError("reply tool_calls is not a list")
    return tuple(parse_tool_call(call) for call in calls)


def parse_tool_call(call: object) -> ToolCall:
    """
    Read one element of `tool_calls`.

    :param object call: The decoded element.
    :returns: Its `function.name` and `function.arguments`.
    :rtype: ToolCall
    :raises ProviderError: If the element or its function is not an object,
        or the name or the arguments are not text.
    """
    function = require_mapping(call, "tool call").get("function")
    function = require_mapping(function, "tool call function")
    name = function.get("name")
    arguments = function.get("arguments")
    if not isinstance(name, str) or not isinstance(arguments, str):
        raise ProviderError("malformed tool call: name and arguments are text")
    return ToolCall(name=name, arguments_json=arguments)


def read_model_name(payload: Mapping[str, Any], fallback_model: str) -> str:
    """
    Read the model name a reply reports, or use the requested one.

    :param Mapping[str, Any] payload: The decoded reply.
    :param str fallback_model: The model that was requested.
    :returns: The reply's `model` when it is non-blank text, else the
        fallback.
    :rtype: str
    """
    model = payload.get("model")
    if isinstance(model, str) and model.strip():
        return model
    return fallback_model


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
    usage = require_mapping(payload, "usage")
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if prompt is None or completion is None:
        return None
    return build_usage(prompt, completion)


def require_mapping(payload: object, what: str) -> Mapping[str, Any]:
    """
    Check that a JSON value is an object.

    :param object payload: Any value decoded from JSON.
    :param str what: Name of the value, used in the error message, for
        example "usage".
    :returns: The same value, typed as a mapping.
    :rtype: Mapping[str, Any]
    :raises ProviderError: If the value is not an object.
    """
    if not isinstance(payload, Mapping):
        raise ProviderError(f"malformed {what}: expected an object")
    return payload


def build_usage(prompt_tokens: object, completion_tokens: object) -> Usage:
    """
    Make a `Usage` from two counts read from JSON.

    :param object prompt_tokens: The prompt count; must be a whole number.
    :param object completion_tokens: The generated count; must be a whole
        number.
    :returns: The validated counts.
    :rtype: Usage
    :raises ProviderError: If a count is not a whole number or is negative.
    """
    if not (is_count(prompt_tokens) and is_count(completion_tokens)):
        raise ProviderError("malformed usage: counts must be integers")
    try:
        return Usage(prompt_tokens, completion_tokens)
    except ValueError as error:
        raise ProviderError(f"malformed usage: {error}") from error


def is_count(value: object) -> TypeGuard[int]:
    """
    Tell whether a JSON value is a whole number (a bool is not one).

    :param object value: Any value decoded from JSON.
    :returns: True for an int that is not a bool; type checkers then see
        an `int`.
    :rtype: TypeGuard[int]
    """
    return isinstance(value, int) and not isinstance(value, bool)


def parse_fingerprint(payload: object) -> str:
    """
    Read the server build id from an OpenAI `system_fingerprint`.

    The value is opaque: llama-server sends `b<build>-<commit>`, other
    servers send something else or nothing.

    :param object payload: The `system_fingerprint` value, or None.
    :returns: The text, or "" when it is missing or not text.
    :rtype: str
    """
    return payload if isinstance(payload, str) else ""


def parse_timings(payload: object) -> Timings | None:
    """
    Read speeds from llama-server's `timings` object.

    Mapping: `prompt_per_second` is `prompt_tps`, `predicted_per_second` is
    `gen_tps`, and `prompt_ms` (the time spent on the prompt) is `ttft`.
    The three values are kept in one tuple, in the order `build_timings`
    takes them.

    :param object payload: The `timings` value of a reply, or None.
    :returns: The speeds, with None for each one the server left out, or
        None when it reported none of them.
    :rtype: Timings | None
    :raises ProviderError: If the object is present but malformed.
    """
    if payload is None:
        return None
    timings = require_mapping(payload, "timings")
    fields = (
        read_optional_number(timings, "prompt_per_second"),
        read_optional_number(timings, "predicted_per_second"),
        read_time_to_first_token(timings),
    )
    if all(field is None for field in fields):
        return None
    return build_timings(*fields)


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


def is_number(value: object) -> bool:
    """
    Tell whether a JSON value is a number (a bool is not one).

    :param object value: Any value decoded from JSON.
    :returns: True for an int or float that is not a bool.
    :rtype: bool
    """
    return isinstance(value, int | float) and not isinstance(value, bool)


def read_time_to_first_token(payload: Mapping[str, Any]) -> timedelta | None:
    """
    Read the time to first token from llama-server's `prompt_ms`.

    :param Mapping[str, Any] payload: The `timings` object.
    :returns: The prompt processing time, or None when it is not reported.
    :rtype: timedelta | None
    :raises ProviderError: If `prompt_ms` is present but not a number.
    """
    prompt_ms = read_optional_number(payload, "prompt_ms")
    if prompt_ms is None:
        return None
    return timedelta(milliseconds=prompt_ms)


def build_timings(
    prompt_tps: float | None,
    gen_tps: float | None,
    ttft: timedelta | None,
) -> Timings:
    """
    Make a `Timings`, reporting bad values as a provider error.

    :param float | None prompt_tps: Prompt speed in tokens per second.
    :param float | None gen_tps: Generation speed in tokens per second.
    :param timedelta | None ttft: Time to first token.
    :returns: The validated timings.
    :rtype: Timings
    :raises ProviderError: If a value is negative.
    """
    try:
        return Timings(prompt_tps=prompt_tps, gen_tps=gen_tps, ttft=ttft)
    except ValueError as error:
        raise ProviderError(f"malformed timings: {error}") from error


def read_finish_reason(choice: Mapping[str, Any]) -> str | None:
    """
    Read why generation ended.

    :param Mapping[str, Any] choice: One element of `choices`.
    :returns: The `finish_reason` text, or None when missing or not text.
    :rtype: str | None
    """
    reason = choice.get("finish_reason")
    return reason if isinstance(reason, str) else None
