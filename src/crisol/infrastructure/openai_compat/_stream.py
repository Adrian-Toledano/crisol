"""Turns the payloads of a streamed reply into domain chunks.

OpenAI-style servers end a stream with an event that has no text, then an
event with only the token counts, then the literal `[DONE]`. llama-server also
sends its `timings` near the end. The domain wants exactly one final chunk
that carries all of that, so this module collects it.

The file is ordered classes, then functions (callers before helpers).
"""

import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from crisol.domain.chat import ChatChunk, Timings, Usage
from crisol.domain.errors import ProviderError
from crisol.infrastructure.openai_compat._wire import (
    parse_timings,
    parse_usage,
    require_mapping,
)


@dataclass(frozen=True, slots=True)
class StreamEvent:
    """
    One payload of a stream, read but not yet merged into chunks.

    :ivar str delta: New reply text. Empty for events that carry none.
    :ivar Usage | None usage: Token counts, if this event has them.
    :ivar Timings | None timings: Speeds, if this event has them.
    :ivar bool is_done: True for the `[DONE]` marker.
    """

    delta: str
    usage: Usage | None
    timings: Timings | None
    is_done: bool


def chunks_from_data(data: Iterable[str]) -> Iterator[ChatChunk]:
    """
    Turn the payloads of a stream into chunks, one of them final.

    Text chunks are produced as events arrive. The final chunk comes at
    `[DONE]` and carries the last usage and timings seen. Payloads after
    `[DONE]` are never read.

    :param Iterable[str] data: The `data` payloads of the SSE events, in
        order.
    :returns: Chunks with `done=False`, then one with `done=True`.
    :rtype: Iterator[ChatChunk]
    :raises ProviderError: If a payload is unreadable, the server sent an
        error, or the stream ends without `[DONE]`.
    """
    usage: Usage | None = None
    timings: Timings | None = None
    for payload in data:
        if not payload.strip():
            continue
        event = parse_stream_event(payload)
        if event.is_done:
            yield ChatChunk(delta="", done=True, usage=usage, timings=timings)
            return
        usage = event.usage or usage
        timings = event.timings or timings
        if event.delta:
            yield ChatChunk(delta=event.delta, done=False)
    raise ProviderError("stream ended before [DONE]")


def parse_stream_event(payload: str) -> StreamEvent:
    """
    Read one SSE payload.

    :param str payload: The `data` of one event: `[DONE]` or JSON.
    :returns: The text, usage and timings it carries, or the done marker.
    :rtype: StreamEvent
    :raises ProviderError: If the payload is not JSON, not an object, holds
        a server error, or has malformed choices, usage or timings.
    """
    done_marker = "[DONE]"
    if payload.strip() == done_marker:
        return StreamEvent(delta="", usage=None, timings=None, is_done=True)
    event = load_event_object(payload)
    raise_if_server_error(event)
    return StreamEvent(
        delta=read_delta(event),
        usage=parse_usage(event.get("usage")),
        timings=parse_timings(event.get("timings")),
        is_done=False,
    )


def load_event_object(payload: str) -> Mapping[str, Any]:
    """
    Decode the JSON of an event and check it is an object.

    :param str payload: The `data` of one event.
    :returns: The decoded object.
    :rtype: Mapping[str, Any]
    :raises ProviderError: If the text is not valid JSON or not an object.
    """
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError as error:
        raise ProviderError("stream event is not valid JSON") from error
    return require_mapping(decoded, "stream event")


def raise_if_server_error(event: Mapping[str, Any]) -> None:
    """
    Raise when an event is an error payload instead of a chunk.

    :param Mapping[str, Any] event: The decoded event.
    :returns: Nothing, when the event has no `error` key.
    :rtype: None
    :raises ProviderError: If the event has an `error`; its message is
        included when the server gave one.
    """
    error = event.get("error")
    if error is None:
        return
    message = error.get("message") if isinstance(error, Mapping) else error
    raise ProviderError(f"server error: {message}")


def read_delta(event: Mapping[str, Any]) -> str:
    """
    Read the new reply text of an event.

    :param Mapping[str, Any] event: The decoded event.
    :returns: `choices[0].delta.content`, or "" when the event has no choice,
        no content, or `null` content.
    :rtype: str
    :raises ProviderError: If `choices` is not a list, or the delta or its
        content has the wrong type.
    """
    choices = event.get("choices", [])
    if not isinstance(choices, list):
        raise ProviderError("stream event choices is not a list")
    if not choices:
        return ""
    delta = require_mapping(choices[0], "stream choice").get("delta") or {}
    content = require_mapping(delta, "stream delta").get("content")
    if content is None:
        return ""
    if not isinstance(content, str):
        raise ProviderError("stream delta content is not text")
    return content
