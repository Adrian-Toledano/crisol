"""Tests for the wire mapping between domain objects and OpenAI-style JSON.

`_wire` is pure: it turns a `ChatRequest` into the JSON body a server
expects, and turns a server's JSON reply into domain objects. No network is
involved, so every case is a plain dictionary. The reply shapes follow what
llama-server (behind llama-swap) sends, including its non-standard `timings`
object.

The file is ordered constants, functions, then tests.
"""

import json
from datetime import timedelta
from typing import Any

import pytest

from crisol.domain.chat import (
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
    Timings,
    ToolCall,
    Usage,
)
from crisol.domain.errors import ProviderError
from crisol.infrastructure.openai_compat._wire import (
    build_request_body,
    parse_chat_response,
    parse_timings,
    parse_usage,
    read_message_tool_calls,
)

HELLO = (Message(Role.USER, "hello"),)
LLAMA_TIMINGS = {
    "prompt_n": 12,
    "prompt_ms": 150.0,
    "prompt_per_second": 80.0,
    "predicted_n": 40,
    "predicted_ms": 2000.0,
    "predicted_per_second": 20.0,
}


def make_request(**option_values: Any) -> ChatRequest:
    """
    Build a one-message request with the given sampling options.

    :param Any option_values: Keyword arguments for `GenerationOptions`.
    :returns: A request for model "m" saying "hello".
    :rtype: ChatRequest
    """
    options = GenerationOptions(**option_values)
    return ChatRequest(model="m", messages=HELLO, options=options)


def make_response(**overrides: Any) -> dict[str, Any]:
    """
    Build a complete non-streaming reply, with some keys replaced.

    :param Any overrides: Top-level keys to set, or replace, in the reply.
    :returns: A reply with one choice, usage and llama-server timings.
    :rtype: dict[str, Any]
    """
    reply: dict[str, Any] = {
        "model": "served-model",
        "choices": [
            {
                "message": {"role": "assistant", "content": "hi there"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 40},
        "timings": dict(LLAMA_TIMINGS),
    }
    reply.update(overrides)
    return reply


def test_body_has_model_messages_and_no_options_by_default() -> None:
    """
    With default options the body carries only what is always required.

    :returns: Nothing. Passes when the body is exactly model, messages and
        `stream: False`.
    :rtype: None
    """
    body = build_request_body(make_request(), stream=False)
    assert body == {
        "model": "m",
        "messages": [{"role": "user", "content": "hello"}],
        "stream": False,
    }


def test_cache_prompt_false_is_sent_only_when_asked() -> None:
    """
    A request that turns the prompt cache off sends `cache_prompt: false`;
    the default request leaves the key out so the server keeps its cache.

    :returns: Nothing. Passes when the key is False when asked and absent
        by default, for both stream settings.
    :rtype: None
    """
    messages = (Message(Role.USER, "hello"),)
    cold = ChatRequest(model="m", messages=messages, cache_prompt=False)
    for stream in (False, True):
        assert build_request_body(cold, stream)["cache_prompt"] is False
        assert "cache_prompt" not in build_request_body(make_request(), stream)


def test_messages_keep_their_order_and_role_names() -> None:
    """
    Every role is sent under its OpenAI name, in conversation order.

    :returns: Nothing. Passes when roles and contents match the input order.
    :rtype: None
    """
    messages = (
        Message(Role.SYSTEM, "be brief"),
        Message(Role.USER, "hi"),
        Message(Role.ASSISTANT, "hello"),
        Message(Role.USER, "bye"),
    )
    request = ChatRequest(model="m", messages=messages)
    body = build_request_body(request, stream=False)
    assert [(m["role"], m["content"]) for m in body["messages"]] == [
        ("system", "be brief"),
        ("user", "hi"),
        ("assistant", "hello"),
        ("user", "bye"),
    ]


def test_every_set_option_is_sent_under_its_openai_name() -> None:
    """
    Options that were set reach the server, stop strings as a list.

    :returns: Nothing. Passes when each option appears with its value.
    :rtype: None
    """
    request = make_request(
        temperature=0.7,
        top_p=0.9,
        max_tokens=256,
        seed=42,
        stop=("END", "STOP"),
    )
    body = build_request_body(request, stream=False)
    assert body["temperature"] == 0.7
    assert body["top_p"] == 0.9
    assert body["max_tokens"] == 256
    assert body["seed"] == 42
    assert body["stop"] == ["END", "STOP"]


def test_zero_valued_options_are_still_sent() -> None:
    """
    Zero is a real choice (greedy sampling, seed 0), not "unset".

    A truthiness check would silently drop these and let the server pick.

    :returns: Nothing. Passes when `temperature` and `seed` are 0 in the body.
    :rtype: None
    """
    body = build_request_body(make_request(temperature=0.0, seed=0), False)
    assert body["temperature"] == 0.0
    assert body["seed"] == 0


def test_unset_options_are_left_out() -> None:
    """
    An option that is None is omitted so the server uses its own default.

    :returns: Nothing. Passes when only the set option is in the body.
    :rtype: None
    """
    body = build_request_body(make_request(max_tokens=10), stream=False)
    for name in ("temperature", "top_p", "seed", "stop"):
        assert name not in body
    assert body["max_tokens"] == 10


def test_streaming_asks_for_a_final_usage_chunk() -> None:
    """
    A streamed request sets `stream` and asks for token usage at the end.

    :returns: Nothing. Passes when `stream` is True and `stream_options`
        includes usage.
    :rtype: None
    """
    body = build_request_body(make_request(), stream=True)
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}


def test_non_streaming_request_has_no_stream_options() -> None:
    """
    `stream_options` is only valid together with `stream: true`.

    :returns: Nothing. Passes when it is absent for a non-streamed request.
    :rtype: None
    """
    body = build_request_body(make_request(), stream=False)
    assert "stream_options" not in body


def test_body_can_be_encoded_as_json() -> None:
    """
    The body holds only JSON types, so it can be sent as it is.

    :returns: Nothing. Passes when `json.dumps` accepts it and it round-trips.
    :rtype: None
    """
    request = make_request(temperature=0.5, stop=("a",))
    body = build_request_body(request, stream=True)
    assert json.loads(json.dumps(body)) == body


def test_usage_is_read_from_the_usage_object() -> None:
    """
    Token counts become a `Usage`.

    :returns: Nothing. Passes when both counts match.
    :rtype: None
    """
    usage = parse_usage({"prompt_tokens": 7, "completion_tokens": 9})
    assert usage == Usage(prompt_tokens=7, completion_tokens=9)


@pytest.mark.parametrize(
    "payload",
    [None, {}, {"prompt_tokens": 7}, {"completion_tokens": 9}],
    ids=["null", "empty", "only-prompt", "only-completion"],
)
def test_missing_or_partial_usage_is_none(payload: Any) -> None:
    """
    Usage the server did not fully report is "unknown", not an error.

    :param Any payload: The `usage` value, supplied by the parametrize table.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    assert parse_usage(payload) is None


@pytest.mark.parametrize(
    "payload",
    [
        "lots",
        {"prompt_tokens": "7", "completion_tokens": 9},
        {"prompt_tokens": -1, "completion_tokens": 9},
        {"prompt_tokens": True, "completion_tokens": 9},
    ],
    ids=["not-a-mapping", "string-count", "negative-count", "bool-count"],
)
def test_malformed_usage_is_a_provider_error(payload: Any) -> None:
    """
    A usage object that is present but wrong means a broken server reply.

    :param Any payload: The `usage` value, supplied by the parametrize table.
    :returns: Nothing. Passes when ProviderError names the usage.
    :rtype: None
    """
    with pytest.raises(ProviderError, match="usage"):
        parse_usage(payload)


def test_llama_server_timings_are_extracted() -> None:
    """
    Speeds and time to first token come from llama-server's `timings`.

    Time to first token is the prompt processing time, `prompt_ms`.

    :returns: Nothing. Passes when the three fields match the input.
    :rtype: None
    """
    timings = parse_timings(LLAMA_TIMINGS)
    assert timings == Timings(
        prompt_tps=80.0,
        gen_tps=20.0,
        ttft=timedelta(milliseconds=150),
    )


@pytest.mark.parametrize("payload", [None, {}], ids=["missing", "empty"])
def test_absent_timings_are_none(payload: Any) -> None:
    """
    A server that sends no timings gives None, never zeros.

    :param Any payload: The `timings` value, supplied by the parametrize
        table.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    assert parse_timings(payload) is None


def test_partial_timings_keep_what_is_there() -> None:
    """
    A field the server omits is None; the others are still reported.

    :returns: Nothing. Passes when only `gen_tps` is set.
    :rtype: None
    """
    timings = parse_timings({"predicted_per_second": 31.5})
    assert timings == Timings(prompt_tps=None, gen_tps=31.5, ttft=None)


@pytest.mark.parametrize(
    "payload",
    [
        "fast",
        {"prompt_per_second": "80"},
        {"predicted_per_second": -1.0},
        {"prompt_ms": -5.0},
    ],
    ids=["not-a-mapping", "string-speed", "negative-speed", "negative-ms"],
)
def test_malformed_timings_are_a_provider_error(payload: Any) -> None:
    """
    Timings that are present but wrong mean a broken server reply.

    :param Any payload: The `timings` value, supplied by the parametrize
        table.
    :returns: Nothing. Passes when ProviderError names the timings.
    :rtype: None
    """
    with pytest.raises(ProviderError, match="timings"):
        parse_timings(payload)


def test_full_response_becomes_a_chat_result() -> None:
    """
    A complete reply maps every field of `ChatResult`.

    :returns: Nothing. Passes when message, model, finish reason, usage and
        timings are all carried over.
    :rtype: None
    """
    result = parse_chat_response(make_response(), fallback_model="m")
    assert result.message == Message(Role.ASSISTANT, "hi there")
    assert result.model == "served-model"
    assert result.finish_reason == "stop"
    assert result.usage == Usage(12, 40)
    assert result.timings == parse_timings(LLAMA_TIMINGS)


def test_response_without_usage_or_timings_still_parses() -> None:
    """
    Servers that omit usage and timings give a result with None for both.

    :returns: Nothing. Passes when both fields are None.
    :rtype: None
    """
    reply = make_response()
    del reply["usage"]
    del reply["timings"]
    result = parse_chat_response(reply, fallback_model="m")
    assert result.usage is None
    assert result.timings is None


def test_missing_finish_reason_is_none() -> None:
    """
    A choice with no `finish_reason` gives None.

    :returns: Nothing. Passes when the result's finish reason is None.
    :rtype: None
    """
    reply = make_response()
    del reply["choices"][0]["finish_reason"]
    result = parse_chat_response(reply, fallback_model="m")
    assert result.finish_reason is None


def test_null_content_becomes_an_empty_message() -> None:
    """
    Some servers send `content: null`, for example for an empty reply.

    :returns: Nothing. Passes when the message content is "".
    :rtype: None
    """
    reply = make_response()
    reply["choices"][0]["message"]["content"] = None
    result = parse_chat_response(reply, fallback_model="m")
    assert result.message == Message(Role.ASSISTANT, "")


def test_missing_model_falls_back_to_the_requested_one() -> None:
    """
    If the reply names no model, the model that was asked for is used.

    :returns: Nothing. Passes when the result carries the fallback name.
    :rtype: None
    """
    reply = make_response()
    del reply["model"]
    result = parse_chat_response(reply, fallback_model="asked-for")
    assert result.model == "asked-for"


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"choices": []},
        {"choices": "none"},
        {"choices": [{}]},
        {"choices": [{"message": {"role": "assistant", "content": 5}}]},
    ],
    ids=[
        "no-choices-key",
        "empty-choices",
        "choices-not-a-list",
        "choice-without-message",
        "content-not-text",
    ],
)
def test_unusable_reply_is_a_provider_error(reply: dict[str, Any]) -> None:
    """
    A reply that has no readable assistant message is an error.

    :param dict[str, Any] reply: The reply, supplied by the parametrize
        table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    with pytest.raises(ProviderError):
        parse_chat_response(reply, fallback_model="m")


def test_reasoning_content_is_read_apart_from_the_text() -> None:
    """
    A reply from a reasoning model has `reasoning_content` beside `content`.

    :returns: Nothing. Passes when the reasoning is on the result and the
        message keeps only the reply.
    :rtype: None
    """
    reply = make_response()
    reply["choices"][0]["message"]["reasoning_content"] = "hmm"
    result = parse_chat_response(reply, fallback_model="m")
    assert result.reasoning == "hmm"
    assert result.message.content == "hi there"


def test_a_reply_without_reasoning_has_an_empty_one() -> None:
    """
    Null or missing `reasoning_content` is "".

    :returns: Nothing. Passes when both give an empty reasoning.
    :rtype: None
    """
    reply = make_response()
    assert parse_chat_response(reply, "m").reasoning == ""
    reply["choices"][0]["message"]["reasoning_content"] = None
    assert parse_chat_response(reply, "m").reasoning == ""


@pytest.mark.parametrize(
    ("think", "expected"),
    [
        (False, {"enable_thinking": False}),
        (True, {"enable_thinking": True}),
    ],
    ids=["off", "on"],
)
def test_the_thinking_switch_is_a_chat_template_kwarg(
    think: bool, expected: dict[str, bool]
) -> None:
    """
    `think` reaches llama-server as `chat_template_kwargs.enable_thinking`.

    :param bool think: The option, from the parametrize table.
    :param dict[str, bool] expected: The kwargs the body must carry.
    :returns: Nothing. Passes when the body holds exactly those kwargs.
    :rtype: None
    """
    body = build_request_body(make_request(think=think), stream=False)
    assert body["chat_template_kwargs"] == expected


def test_an_unset_thinking_switch_leaves_the_server_default() -> None:
    """
    With `think=None` the body has no template kwargs at all.

    :returns: Nothing. Passes when the key is absent.
    :rtype: None
    """
    body = build_request_body(make_request(), stream=True)
    assert "chat_template_kwargs" not in body


@pytest.mark.parametrize("value", [123, 0, [], {}], ids=repr)
def test_a_reply_reasoning_that_is_not_text_is_a_provider_error(
    value: object,
) -> None:
    """
    `reasoning_content` of any non-text type is rejected, falsy ones too;
    only null counts as absent.

    :param object value: The wrong value, from the parametrize table.
    :returns: Nothing. Passes when ProviderError names the reasoning.
    :rtype: None
    """
    reply = make_response()
    reply["choices"][0]["message"]["reasoning_content"] = value
    with pytest.raises(
        ProviderError, match="reply message reasoning is not text"
    ):
        parse_chat_response(reply, fallback_model="m")


WEATHER_TOOL = {
    "type": "function",
    "function": {"name": "get_weather", "parameters": {"type": "object"}},
}


def test_tools_are_sent_as_json_objects_and_left_out_when_empty() -> None:
    """
    Each tool text goes on the wire as the JSON object it holds.

    :returns: Nothing. Passes when `tools` holds the decoded objects in
        order, and the key is absent for a request without tools.
    :rtype: None
    """
    plain = make_request()
    with_tools = ChatRequest(
        model="m",
        messages=HELLO,
        tools=(json.dumps(WEATHER_TOOL), json.dumps(WEATHER_TOOL)),
    )
    assert "tools" not in build_request_body(plain, stream=False)
    body = build_request_body(with_tools, stream=True)
    assert body["tools"] == [WEATHER_TOOL, WEATHER_TOOL]


def test_a_reply_with_tool_calls_keeps_name_and_raw_arguments() -> None:
    """
    The tool calls of the first choice become `ToolCall`s, in order.

    :returns: Nothing. Passes when names and argument texts are carried over
        unparsed, and a reply without tool calls (or null) gives none.
    :rtype: None
    """
    calls = [
        {"function": {"name": "a", "arguments": '{"x": 1}'}},
        {"function": {"name": "b", "arguments": "{}"}},
    ]
    reply = make_response()
    reply["choices"][0]["message"]["tool_calls"] = calls
    result = parse_chat_response(reply, fallback_model="m")
    assert result.tool_calls == (
        ToolCall("a", '{"x": 1}'),
        ToolCall("b", "{}"),
    )
    reply["choices"][0]["message"]["tool_calls"] = None
    assert parse_chat_response(reply, "m").tool_calls == ()
    assert parse_chat_response(make_response(), "m").tool_calls == ()


@pytest.mark.parametrize(
    "calls",
    [
        "x",
        [1],
        [{"function": "x"}],
        [{"function": {"arguments": "{}"}}],
        [{"function": {"name": "a", "arguments": 3}}],
    ],
)
def test_malformed_tool_calls_are_a_provider_error(calls: Any) -> None:
    """
    A tool call that is not a well-formed object is a provider error.

    :param Any calls: A bad `tool_calls` value.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    reply = make_response()
    reply["choices"][0]["message"]["tool_calls"] = calls
    with pytest.raises(ProviderError):
        parse_chat_response(reply, fallback_model="m")


def test_a_message_that_is_null_has_no_tool_calls() -> None:
    """
    A choice whose message is null or missing yields no tool calls, not an
    error (the text reader is the one that refuses it).

    :returns: Nothing. Passes when both give an empty tuple.
    :rtype: None
    """
    assert read_message_tool_calls({"message": None}) == ()
    assert read_message_tool_calls({}) == ()


def test_only_the_first_choice_is_read_for_tool_calls() -> None:
    """
    A second choice with tool calls is ignored.

    :returns: Nothing. Passes when the calls are those of choice 0.
    :rtype: None
    """
    first = {"function": {"name": "a", "arguments": "{}"}}
    second = {"function": {"name": "b", "arguments": "{}"}}
    reply = make_response()
    reply["choices"][0]["message"]["tool_calls"] = [first]
    reply["choices"].append(
        {"message": {"role": "assistant", "tool_calls": [second]}}
    )
    result = parse_chat_response(reply, fallback_model="m")
    assert result.tool_calls == (ToolCall("a", "{}"),)
