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

from crisol.domain.chat import ChatChunk, Timings, ToolCall, Usage
from crisol.domain.errors import ProviderError
from crisol.infrastructure.openai_compat._wire import (
    parse_fingerprint,
    parse_timings,
    parse_usage,
    require_mapping,
)
from crisol.infrastructure.whole_number import is_count


@dataclass(frozen=True, slots=True)
class ToolFragment:
    """
    A piece of one tool call, as a stream event carries it.

    :ivar int index: Which tool call the piece belongs to.
    :ivar str name: The function name, empty when this piece has none.
    :ivar str arguments: New argument text, empty when this piece has none.
    """

    index: int
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class StreamEvent:
    """
    One payload of a stream, read but not yet merged into chunks.

    :ivar str delta: New reply text. Empty for events that carry none.
    :ivar Usage | None usage: Token counts, if this event has them.
    :ivar Timings | None timings: Speeds, if this event has them.
    :ivar bool is_done: True for the `[DONE]` marker.
    :ivar str reasoning: New thinking text. Empty for events that carry none.
    :ivar str fingerprint: The `system_fingerprint`, or empty when absent.
    :ivar tuple[ToolFragment, ...] tool_fragments: Tool call pieces, if any.
    """

    delta: str
    usage: Usage | None
    timings: Timings | None
    is_done: bool
    reasoning: str = ""
    fingerprint: str = ""
    tool_fragments: tuple[ToolFragment, ...] = ()


def chunks_from_data(data: Iterable[str]) -> Iterator[ChatChunk]:
    """
    Turn the payloads of a stream into chunks, one of them final.

    Text chunks are produced as events arrive. The final chunk comes at
    `[DONE]` and carries the last usage, timings and fingerprint seen, and
    the tool calls assembled from all fragments.
    Payloads after `[DONE]` are never read.

    :param Iterable[str] data: The `data` payloads of the SSE events, in
        order.
    :returns: Chunks with `done=False`, then one with `done=True`.
    :rtype: Iterator[ChatChunk]
    :raises ProviderError: If a payload is unreadable, the server sent an
        error, or the stream ends without `[DONE]`.
    """
    usage: Usage | None = None
    timings: Timings | None = None
    fingerprint = ""
    fragments: list[ToolFragment] = []
    for payload in data:
        if not payload.strip():
            continue
        event = parse_stream_event(payload)
        if event.is_done:
            yield ChatChunk(
                delta="",
                done=True,
                usage=usage,
                timings=timings,
                server_fingerprint=fingerprint,
                tool_calls=join_tool_fragments(fragments),
            )
            return
        usage = event.usage or usage
        timings = event.timings or timings
        fingerprint = event.fingerprint or fingerprint
        fragments.extend(event.tool_fragments)
        if event.delta or event.reasoning:
            yield ChatChunk(
                delta=event.delta, done=False, reasoning=event.reasoning
            )
    raise ProviderError("stream ended before [DONE]")


def parse_stream_event(payload: str) -> StreamEvent:
    """
    Read one SSE payload.

    :param str payload: The `data` of one event: `[DONE]` or JSON.
    :returns: The text, thinking, usage, timings and fingerprint it carries,
        or the done marker.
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
        reasoning=read_reasoning(event),
        fingerprint=parse_fingerprint(event.get("system_fingerprint")),
        tool_fragments=read_tool_fragments(event),
    )


def join_tool_fragments(
    fragments: Iterable[ToolFragment],
) -> tuple[ToolCall, ...]:
    """
    Merge the pieces of each tool call.

    :param Iterable[ToolFragment] fragments: The pieces, in arrival order.
    :returns: One call per index, in index order. The name is the first one
        sent; the arguments are all the pieces joined.
    :rtype: tuple[ToolCall, ...]
    """
    names: dict[int, str] = {}
    arguments: dict[int, str] = {}
    for fragment in fragments:
        names.setdefault(fragment.index, "")
        names[fragment.index] = names[fragment.index] or fragment.name
        arguments[fragment.index] = (
            arguments.get(fragment.index, "") + fragment.arguments
        )
    return tuple(
        ToolCall(name=names[index], arguments_json=arguments[index])
        for index in sorted(names)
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
    return read_delta_text(event, "content", "content")


def read_reasoning(event: Mapping[str, Any]) -> str:
    """
    Read the new thinking text of an event.

    :param Mapping[str, Any] event: The decoded event.
    :returns: `choices[0].delta.reasoning_content`, or "" when it is missing
        or null.
    :rtype: str
    :raises ProviderError: If the reasoning is not text.
    """
    return read_delta_text(event, "reasoning_content", "reasoning")


def read_delta_text(event: Mapping[str, Any], key: str, label: str) -> str:
    """
    Read one text field of the first choice's delta.

    :param Mapping[str, Any] event: The decoded event.
    :param str key: The delta field: `content` or `reasoning_content`.
    :param str label: How errors name the field: `content` or `reasoning`.
    :returns: The text, or "" when the event has no choice or the field is
        missing or null.
    :rtype: str
    :raises ProviderError: If `choices` is not a list, or the delta or the
        field has the wrong type.
    """
    choices = event.get("choices", [])
    if not isinstance(choices, list):
        raise ProviderError("stream event choices is not a list")
    if not choices:
        return ""
    delta = require_mapping(choices[0], "stream choice").get("delta") or {}
    text = require_mapping(delta, "stream delta").get(key)
    if text is None:
        return ""
    if not isinstance(text, str):
        raise ProviderError(f"stream delta {label} is not text")
    return text


def read_tool_fragments(event: Mapping[str, Any]) -> tuple[ToolFragment, ...]:
    """
    Read the tool call pieces of an event.

    :param Mapping[str, Any] event: The decoded event.
    :returns: The pieces of `choices[0].delta.tool_calls`, empty when the
        event has no choice or no tool calls.
    :rtype: tuple[ToolFragment, ...]
    :raises ProviderError: If `choices` is not a list, or the tool calls are
        not a list of well-formed pieces.
    """
    choices = event.get("choices", [])
    if not isinstance(choices, list):
        raise ProviderError("stream event choices is not a list")
    if not choices:
        return ()
    delta = require_mapping(choices[0], "stream choice").get("delta") or {}
    pieces = require_mapping(delta, "stream delta").get("tool_calls")
    if pieces is None:
        return ()
    if not isinstance(pieces, list):
        raise ProviderError("stream delta tool_calls is not a list")
    return tuple(parse_tool_fragment(piece) for piece in pieces)


def parse_tool_fragment(piece: object) -> ToolFragment:
    """
    Read one element of a delta's `tool_calls`.

    :param object piece: The decoded element.
    :returns: Its index (0 when absent), name and argument text.
    :rtype: ToolFragment
    :raises ProviderError: If the element or its function is not an object,
        the index is not a whole number, or the name or arguments are not
        text.
    """
    fields = require_mapping(piece, "tool call piece")
    index = fields.get("index", 0)
    function = fields.get("function") or {}
    function = require_mapping(function, "tool call function")
    name = function.get("name") or ""
    arguments = function.get("arguments") or ""
    if not is_count(index):
        raise ProviderError("stream tool call index is not a whole number")
    if not isinstance(name, str) or not isinstance(arguments, str):
        raise ProviderError("stream tool call name and arguments are text")
    return ToolFragment(index=index, name=name, arguments=arguments)
