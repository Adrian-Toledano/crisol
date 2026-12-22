"""Tests for turning SSE payloads into domain chunks.

`parse_stream_event` reads one payload. `chunks_from_data` turns a whole
stream of payloads into `ChatChunk`s, with exactly one final chunk that
carries the usage and timings the server sent near the end. The reply shapes
follow llama-server (behind llama-swap).

The file is ordered constants, functions, then tests.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest

from crisol.domain.chat import ChatChunk, Timings, ToolCall, Usage
from crisol.domain.errors import ProviderError
from crisol.infrastructure.openai_compat._sse import SseParser
from crisol.infrastructure.openai_compat._stream import (
    StreamEvent,
    chunks_from_data,
    parse_stream_event,
)

DONE = "[DONE]"
TIMINGS = {"prompt_per_second": 80.0, "predicted_per_second": 20.0}


def payload(**choice_and_extras: Any) -> str:
    """
    Make the JSON text of one stream event.

    :param Any choice_and_extras: Top-level keys of the event.
    :returns: The event as JSON text.
    :rtype: str
    """
    return json.dumps(choice_and_extras)


def delta_event(text: str | None) -> str:
    """
    Make an event that carries a piece of reply text.

    :param str | None text: The new text, or None for `content: null`.
    :returns: The event as JSON text.
    :rtype: str
    """
    choice = {"delta": {"content": text}, "finish_reason": None}
    return payload(choices=[choice])


def reasoning_event(text: str | None, content: str | None = None) -> str:
    """
    Make an event that carries a piece of the model's thinking.

    :param str | None text: The new reasoning text, or None for null.
    :param str | None content: Reply text in the same event, if any.
    :returns: The event as JSON text.
    :rtype: str
    """
    delta = {"reasoning_content": text, "content": content}
    return payload(choices=[{"delta": delta, "finish_reason": None}])


def finish_event(**extras: Any) -> str:
    """
    Make the event that says generation stopped, with an empty delta.

    :param Any extras: Extra top-level keys, such as `timings`.
    :returns: The event as JSON text.
    :rtype: str
    """
    choice = {"delta": {}, "finish_reason": "stop"}
    return payload(choices=[choice], **extras)


def usage_event() -> str:
    """
    Make the last event a server sends when asked for usage: no choices.

    :returns: The event as JSON text.
    :rtype: str
    """
    usage = {"prompt_tokens": 5, "completion_tokens": 9}
    return payload(choices=[], usage=usage)


def collect(data: list[str]) -> list[ChatChunk]:
    """
    Run `chunks_from_data` over a list and gather every chunk.

    :param list[str] data: The SSE payloads, in order.
    :returns: All chunks produced.
    :rtype: list[ChatChunk]
    """
    return list(chunks_from_data(iter(data)))


def test_a_content_event_has_its_delta() -> None:
    """
    The new text of a chunk is read from `delta.content`.

    :returns: Nothing. Passes when the event's delta is the text.
    :rtype: None
    """
    event = parse_stream_event(delta_event("hi"))
    assert event == StreamEvent("hi", None, None, False)


def test_done_marker_is_recognised() -> None:
    """
    The literal `[DONE]` ends the stream, spaces around it are fine.

    :returns: Nothing. Passes when the event is marked done.
    :rtype: None
    """
    assert parse_stream_event(f" {DONE} \n").is_done is True


@pytest.mark.parametrize(
    "text",
    [
        payload(choices=[{"delta": {"role": "assistant"}}]),
        delta_event(None),
        finish_event(),
    ],
    ids=["role-only-delta", "null-content", "empty-delta-at-finish"],
)
def test_events_without_text_have_an_empty_delta(text: str) -> None:
    """
    First, null and closing events carry no text.

    :param str text: The event, supplied by the parametrize table.
    :returns: Nothing. Passes when the delta is "" and the event is not done.
    :rtype: None
    """
    event = parse_stream_event(text)
    assert event.delta == ""
    assert event.is_done is False


def test_usage_only_event_carries_the_usage() -> None:
    """
    The event with no choices holds the token counts.

    :returns: Nothing. Passes when usage is read and the delta is empty.
    :rtype: None
    """
    event = parse_stream_event(usage_event())
    assert event.usage == Usage(5, 9)
    assert event.delta == ""


def test_timings_on_the_finish_event_are_read() -> None:
    """
    llama-server puts its `timings` object on the closing event.

    :returns: Nothing. Passes when speeds are read from it.
    :rtype: None
    """
    event = parse_stream_event(finish_event(timings=TIMINGS))
    assert event.timings == Timings(80.0, 20.0, None)


def test_error_payload_is_a_provider_error_with_its_message() -> None:
    """
    A server may send `{"error": ...}` instead of a chunk, even mid-stream.

    :returns: Nothing. Passes when ProviderError carries the server message.
    :rtype: None
    """
    text = payload(error={"message": "out of memory", "type": "server"})
    with pytest.raises(ProviderError, match="out of memory"):
        parse_stream_event(text)


@pytest.mark.parametrize(
    "text",
    ["{not json", "[1, 2]", '"text"', payload(choices="x")],
    ids=["invalid-json", "list", "string", "choices-not-a-list"],
)
def test_unreadable_events_are_a_provider_error(text: str) -> None:
    """
    Bad JSON or the wrong shape means a broken stream.

    :param str text: The event, supplied by the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    with pytest.raises(ProviderError):
        parse_stream_event(text)


def test_malformed_usage_in_an_event_is_a_provider_error() -> None:
    """
    The same checks as for a whole reply apply to usage in a stream.

    :returns: Nothing. Passes when ProviderError names the usage.
    :rtype: None
    """
    text = payload(
        choices=[], usage={"prompt_tokens": "x", "completion_tokens": 1}
    )
    with pytest.raises(ProviderError, match="usage"):
        parse_stream_event(text)


def test_chunks_concatenate_to_the_whole_text() -> None:
    """
    The deltas, joined, are the reply.

    :returns: Nothing. Passes when the non-final chunks join to the text.
    :rtype: None
    """
    data = [delta_event("Hel"), delta_event("lo"), finish_event(), DONE]
    chunks = collect(data)
    assert "".join(chunk.delta for chunk in chunks) == "Hello"


def test_there_is_exactly_one_final_chunk_and_it_is_last() -> None:
    """
    Only the last chunk is done, and it is the only one.

    :returns: Nothing. Passes when one chunk has `done` and it is the last.
    :rtype: None
    """
    chunks = collect(
        [delta_event("a"), delta_event("b"), finish_event(), DONE]
    )
    assert [chunk.done for chunk in chunks] == [False, False, True]


def test_final_chunk_carries_usage_and_timings_seen_earlier() -> None:
    """
    Usage and timings arrive on earlier events but belong to the final chunk.

    :returns: Nothing. Passes when the final chunk has both.
    :rtype: None
    """
    data = [
        delta_event("a"),
        finish_event(timings=TIMINGS),
        usage_event(),
        DONE,
    ]
    final = collect(data)[-1]
    assert final.usage == Usage(5, 9)
    assert final.timings == Timings(80.0, 20.0, None)


def test_final_chunk_has_none_when_the_server_sent_neither() -> None:
    """
    No usage and no timings in the stream means None, not zeros.

    :returns: Nothing. Passes when both fields of the final chunk are None.
    :rtype: None
    """
    final = collect([delta_event("a"), finish_event(), DONE])[-1]
    assert final.usage is None
    assert final.timings is None


def test_an_empty_reply_is_one_final_chunk() -> None:
    """
    A stream with no text still ends with exactly one final chunk.

    :returns: Nothing. Passes when the only chunk is done with no text.
    :rtype: None
    """
    chunks = collect([finish_event(), DONE])
    assert chunks == [ChatChunk(delta="", done=True)]


def test_a_stream_that_ends_without_done_is_an_error() -> None:
    """
    A connection that closes early must not look like a finished reply.

    :returns: Nothing. Passes when ProviderError is raised after the chunks
        that did arrive.
    :rtype: None
    """
    chunks: Iterator[ChatChunk] = chunks_from_data(iter([delta_event("a")]))
    assert next(chunks).delta == "a"
    with pytest.raises(ProviderError, match=r"\[DONE\]"):
        next(chunks)


def test_an_error_event_mid_stream_stops_the_stream() -> None:
    """
    Text that arrived before the error is still delivered, then it raises.

    :returns: Nothing. Passes when the first chunk comes, then ProviderError.
    :rtype: None
    """
    error = payload(error={"message": "boom"})
    chunks = chunks_from_data(iter([delta_event("a"), error, DONE]))
    assert next(chunks).delta == "a"
    with pytest.raises(ProviderError, match="boom"):
        next(chunks)


def test_blank_payloads_are_skipped() -> None:
    """
    An empty `data:` payload is not an event worth parsing.

    :returns: Nothing. Passes when the chunks equal those without blanks.
    :rtype: None
    """
    data = ["", delta_event("a"), "", finish_event(), DONE]
    assert [chunk.delta for chunk in collect(data)] == ["a", ""]


def test_nothing_after_done_is_read() -> None:
    """
    Anything following `[DONE]` is ignored, even if it is garbage.

    :returns: Nothing. Passes when no error is raised and the last chunk is
        the final one.
    :rtype: None
    """
    chunks = collect([delta_event("a"), finish_event(), DONE, "{garbage"])
    assert chunks[-1].done is True


def test_raw_bytes_cut_anywhere_become_the_same_chunks() -> None:
    """
    The parser and the chunk builder work together on a realistic stream.

    The stream is cut in two at every byte position and the chunks must not
    change.

    :returns: Nothing. Passes when every cut gives the same chunks.
    :rtype: None
    """
    events = [
        delta_event("café "),
        delta_event("✓"),
        finish_event(timings=TIMINGS),
        usage_event(),
        DONE,
    ]
    raw = "".join(f"data: {event}\n\n" for event in events).encode()
    expected = collect(events)
    for cut in range(len(raw) + 1):
        parser = SseParser()
        data = parser.feed(raw[:cut]) + parser.feed(raw[cut:])
        assert collect(data) == expected, cut
    assert expected[-1].timings == Timings(80.0, 20.0, None)
    assert expected[-1].usage == Usage(5, 9)


def test_a_reasoning_event_has_its_reasoning_and_no_delta() -> None:
    """
    Thinking is read from `delta.reasoning_content`, apart from the text.

    :returns: Nothing. Passes when the reasoning is set and the delta is "".
    :rtype: None
    """
    event = parse_stream_event(reasoning_event("hmm"))
    assert (event.delta, event.reasoning) == ("", "hmm")


def test_a_null_reasoning_is_an_empty_string() -> None:
    """
    A reply event has `reasoning_content` null or missing: no reasoning.

    :returns: Nothing. Passes when the reasoning is "" for both.
    :rtype: None
    """
    assert parse_stream_event(reasoning_event(None, "a")).reasoning == ""
    assert parse_stream_event(delta_event("a")).reasoning == ""


def test_reasoning_chunks_come_before_the_text_and_stay_apart() -> None:
    """
    Reasoning deltas become chunks of their own and never join the text.

    :returns: Nothing. Passes when the reasoning and the text each join to
        their own pieces.
    :rtype: None
    """
    data = [
        reasoning_event("a"),
        reasoning_event("b"),
        delta_event("X"),
        finish_event(),
        DONE,
    ]
    chunks = collect(data)
    assert "".join(c.reasoning for c in chunks) == "ab"
    assert "".join(c.delta for c in chunks) == "X"


@pytest.mark.parametrize("value", [3, 0, [], False], ids=repr)
@pytest.mark.parametrize(
    ("key", "name"),
    [("content", "content"), ("reasoning_content", "reasoning")],
)
def test_a_delta_field_that_is_not_text_is_a_provider_error(
    key: str, name: str, value: object
) -> None:
    """
    Content or reasoning that is not text is rejected, even when the value
    is falsy (0, an empty list, false): only null means "no text".

    :param str key: The delta field, from the parametrize table.
    :param str name: The word the error uses for it.
    :param object value: The wrong value, from the parametrize table.
    :returns: Nothing. Passes when ProviderError names the field.
    :rtype: None
    """
    text = payload(choices=[{"delta": {key: value}}])
    with pytest.raises(ProviderError, match=f"delta {name} is not text"):
        parse_stream_event(text)


def test_the_final_chunk_carries_the_fingerprint_seen_earlier() -> None:
    """
    The fingerprint of any event ends up on the final chunk only.

    :returns: Nothing. Passes when the last chunk has the fingerprint and
        the text chunks keep the empty default.
    :rtype: None
    """
    events = [
        payload(
            choices=[{"delta": {"content": "a"}}],
            system_fingerprint="b13119-d26407674",
        ),
        payload(choices=[], timings=TIMINGS),
        DONE,
    ]
    chunks = list(chunks_from_data(events))
    assert chunks[-1].server_fingerprint == "b13119-d26407674"
    assert chunks[0].server_fingerprint == ""


def test_the_final_chunk_carries_the_latest_fingerprint() -> None:
    """
    When two events report different fingerprints, the later one wins, and
    an event without one does not erase it.

    :returns: Nothing. Passes when the last chunk has the second value.
    :rtype: None
    """
    events = [
        payload(
            choices=[{"delta": {"content": "a"}}], system_fingerprint="b1-aaa"
        ),
        payload(
            choices=[{"delta": {"content": "b"}}], system_fingerprint="b2-bbb"
        ),
        payload(choices=[{"delta": {"content": "c"}}]),
        DONE,
    ]
    assert list(chunks_from_data(events))[-1].server_fingerprint == "b2-bbb"


@pytest.mark.parametrize("value", [None, 7, ["b1"], {"a": 1}, True])
def test_a_missing_or_non_text_fingerprint_is_empty(value: object) -> None:
    """
    The fingerprint is opaque and optional: anything but text means unknown.

    :param object value: A `system_fingerprint` that is not a string.
    :returns: Nothing. Passes when the event has the empty fingerprint.
    :rtype: None
    """
    event = parse_stream_event(payload(system_fingerprint=value))
    assert event.fingerprint == ""
    assert parse_stream_event(payload()).fingerprint == ""


def tool_event(index: int, **function: str) -> str:
    """
    Make an event that carries a fragment of one tool call.

    :param int index: Which tool call the fragment belongs to.
    :param str function: The `name` and/or `arguments` fragment.
    :returns: The event as JSON text.
    :rtype: str
    """
    fragment = {"index": index, "function": function}
    return payload(choices=[{"delta": {"tool_calls": [fragment]}}])


def test_tool_call_fragments_are_joined_on_the_final_chunk() -> None:
    """
    Fragments with the same index are merged: the name once, the arguments
    concatenated, and the result is on the final chunk only.

    :returns: Nothing. Passes when two interleaved calls come out whole and
        in index order on the last chunk, and no other chunk has any.
    :rtype: None
    """
    events = [
        tool_event(0, name="a", arguments=""),
        tool_event(1, name="b", arguments='{"y"'),
        tool_event(0, arguments='{"x":'),
        tool_event(0, arguments=" 1}"),
        tool_event(1, arguments=": 2}"),
        DONE,
    ]
    chunks = list(chunks_from_data(events))
    assert chunks[-1].tool_calls == (
        ToolCall("a", '{"x": 1}'),
        ToolCall("b", '{"y": 2}'),
    )
    assert all(chunk.tool_calls == () for chunk in chunks[:-1])


def test_a_stream_without_tool_calls_has_none() -> None:
    """
    A plain text stream ends with no tool calls.

    :returns: Nothing. Passes when the final chunk has an empty tuple.
    :rtype: None
    """
    chunks = list(chunks_from_data([delta_event("a"), DONE]))
    assert chunks[-1].tool_calls == ()


@pytest.mark.parametrize(
    "fragments",
    [
        "x",
        [1],
        [{"index": "0"}],
        [{"index": True}],
        [{"index": 0, "function": "x"}],
    ],
)
def test_malformed_tool_call_fragments_are_a_provider_error(
    fragments: Any,
) -> None:
    """
    A fragment list that is not well-formed is a provider error.

    :param Any fragments: A bad `delta.tool_calls` value.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    event = payload(choices=[{"delta": {"tool_calls": fragments}}])
    with pytest.raises(ProviderError):
        list(chunks_from_data([event, DONE]))


def test_a_name_sent_in_two_pieces_keeps_the_first() -> None:
    """
    The first non-empty name of a call wins; a later one is ignored.

    :returns: Nothing. Passes when the call has the first name and all the
        arguments.
    :rtype: None
    """
    events = [
        tool_event(0, name="first", arguments="{"),
        tool_event(0, name="second", arguments="}"),
        DONE,
    ]
    chunks = list(chunks_from_data(events))
    assert chunks[-1].tool_calls == (ToolCall("first", "{}"),)


def test_fragments_arriving_index_one_then_zero_come_out_in_order() -> None:
    """
    Calls come out by index, not by arrival.

    :returns: Nothing. Passes when index 0 comes before index 1.
    :rtype: None
    """
    events = [
        tool_event(1, name="b", arguments="{}"),
        tool_event(0, name="a", arguments="{}"),
        DONE,
    ]
    chunks = list(chunks_from_data(events))
    assert [c.name for c in chunks[-1].tool_calls] == ["a", "b"]


def test_a_fragment_without_index_joins_index_zero() -> None:
    """
    A piece with no `index` belongs to call 0.

    :returns: Nothing. Passes when the pieces are one call.
    :rtype: None
    """
    bare = {"function": {"arguments": " 1}"}}
    events = [
        tool_event(0, name="a", arguments="{"),
        payload(choices=[{"delta": {"tool_calls": [bare]}}]),
        DONE,
    ]
    chunks = list(chunks_from_data(events))
    assert chunks[-1].tool_calls == (ToolCall("a", "{ 1}"),)


def test_a_call_that_never_names_itself_keeps_an_empty_name() -> None:
    """
    No name in any piece gives the empty name, with the arguments.

    :returns: Nothing. Passes when the call has name "".
    :rtype: None
    """
    events = [tool_event(0, arguments="{}"), DONE]
    chunks = list(chunks_from_data(events))
    assert chunks[-1].tool_calls == (ToolCall("", "{}"),)


@pytest.mark.parametrize(
    "function",
    [{"name": 5}, {"arguments": 5}, {"name": ["a"], "arguments": "{}"}],
)
def test_a_tool_name_or_arguments_that_is_not_text_is_an_error(
    function: Any,
) -> None:
    """
    Non-text name or arguments in a piece are a provider error.

    :param Any function: A bad `function` object.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    fragment = {"index": 0, "function": function}
    event = payload(choices=[{"delta": {"tool_calls": [fragment]}}])
    with pytest.raises(ProviderError):
        list(chunks_from_data([event, DONE]))


def test_choices_that_are_not_a_list_are_an_error_for_tool_pieces() -> None:
    """
    A non-list `choices` is a provider error, for text and tool pieces.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    with pytest.raises(ProviderError, match="choices is not a list"):
        list(chunks_from_data([payload(choices="x"), DONE]))


def test_only_the_first_choice_is_read_for_tool_pieces() -> None:
    """
    Pieces of a second choice are ignored.

    :returns: Nothing. Passes when only the first choice's call remains.
    :rtype: None
    """
    first = {"index": 0, "function": {"name": "a", "arguments": "{}"}}
    second = {"index": 1, "function": {"name": "b", "arguments": "{}"}}
    event = payload(
        choices=[
            {"delta": {"tool_calls": [first]}},
            {"delta": {"tool_calls": [second]}},
        ]
    )
    chunks = list(chunks_from_data([event, DONE]))
    assert chunks[-1].tool_calls == (ToolCall("a", "{}"),)
