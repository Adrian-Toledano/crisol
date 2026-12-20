"""Tests for the chat entities of the domain layer (plan section 3).

Every entity is a frozen dataclass that validates itself on construction, so
an invalid value can never reach the application layer.

The file is ordered classes, then functions, then tests.
"""

from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import timedelta

import pytest

import crisol.domain
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    Timings,
    ToolCall,
    Usage,
)

USER_HELLO = Message(Role.USER, "hello")
ASSISTANT_HI = Message(Role.ASSISTANT, "hi")
SOME_USAGE = Usage(prompt_tokens=3, completion_tokens=5)
SOME_TIMINGS = Timings(
    prompt_tps=100.0, gen_tps=25.5, ttft=timedelta(milliseconds=120)
)


def test_role_values_are_the_lowercase_names_of_the_openai_contract() -> None:
    """
    The three roles serialize to the strings the OpenAI contract uses.

    :returns: Nothing. Passes when each role equals its wire string.
    :rtype: None
    """
    assert Role.SYSTEM.value == "system"
    assert Role.USER.value == "user"
    assert Role.ASSISTANT.value == "assistant"


def test_message_keeps_its_role_and_content() -> None:
    """
    A message exposes exactly the role and content it was built with.

    :returns: Nothing. Passes when both attributes match the inputs.
    :rtype: None
    """
    message = Message(Role.USER, "hello")
    assert message.role is Role.USER
    assert message.content == "hello"


def test_message_cannot_be_modified_after_creation() -> None:
    """
    Assigning to a field of a message raises, so messages are immutable.

    :returns: Nothing. Passes when the assignment raises FrozenInstanceError.
    :rtype: None
    """
    message = Message(Role.USER, "hello")
    with pytest.raises(FrozenInstanceError):
        message.content = "changed"  # type: ignore[misc]


def test_generation_options_default_to_no_overrides() -> None:
    """
    With no arguments, no sampling option is set and there are no stop words.

    :returns: Nothing. Passes when every option is None and stop is empty.
    :rtype: None
    """
    options = GenerationOptions()
    assert options.temperature is None
    assert options.top_p is None
    assert options.max_tokens is None
    assert options.seed is None
    assert options.stop == ()
    assert options.think is None


@pytest.mark.parametrize(
    "build_options",
    [
        pytest.param(lambda: GenerationOptions(temperature=0.0), id="t=0"),
        pytest.param(lambda: GenerationOptions(temperature=2.0), id="t=2"),
        pytest.param(lambda: GenerationOptions(top_p=1.0), id="top_p=1"),
        pytest.param(lambda: GenerationOptions(top_p=0.01), id="top_p=0.01"),
        pytest.param(lambda: GenerationOptions(max_tokens=1), id="max=1"),
        pytest.param(lambda: GenerationOptions(seed=-5), id="negative-seed"),
        pytest.param(lambda: GenerationOptions(stop=("\n",)), id="stop"),
    ],
)
def test_generation_options_accept_boundary_values(
    build_options: Callable[[], GenerationOptions],
) -> None:
    """
    Values at the edge of the valid range are accepted.

    :param Callable[[], GenerationOptions] build_options: Builds options with
        one boundary value, supplied by the parametrize table.
    :returns: Nothing. Passes when building the options does not raise.
    :rtype: None
    """
    assert build_options() is not None


@pytest.mark.parametrize(
    ("build_options", "field_name"),
    [
        pytest.param(
            lambda: GenerationOptions(temperature=-0.1),
            "temperature",
            id="negative-temperature",
        ),
        pytest.param(
            lambda: GenerationOptions(top_p=0.0), "top_p", id="top_p-zero"
        ),
        pytest.param(
            lambda: GenerationOptions(top_p=1.1), "top_p", id="top_p-above-1"
        ),
        pytest.param(
            lambda: GenerationOptions(max_tokens=0),
            "max_tokens",
            id="max_tokens-zero",
        ),
        pytest.param(
            lambda: GenerationOptions(max_tokens=-1),
            "max_tokens",
            id="max_tokens-negative",
        ),
        pytest.param(
            lambda: GenerationOptions(stop=("",)),
            "stop",
            id="empty-stop-word",
        ),
    ],
)
def test_generation_options_reject_out_of_range_values(
    build_options: Callable[[], GenerationOptions], field_name: str
) -> None:
    """
    An out-of-range option raises ValueError that names the bad field.

    :param Callable[[], GenerationOptions] build_options: Builds options with
        one invalid value, supplied by the parametrize table.
    :param str field_name: The field the error message must mention.
    :returns: Nothing. Passes when ValueError is raised and names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field_name):
        build_options()


def test_chat_request_keeps_model_messages_and_options() -> None:
    """
    A request exposes the model id, the messages and the options it was given.

    :returns: Nothing. Passes when all three attributes match the inputs.
    :rtype: None
    """
    options = GenerationOptions(temperature=0.2)
    request = ChatRequest(
        model="qwen3-8b-q4_k_m", messages=(USER_HELLO,), options=options
    )
    assert request.model == "qwen3-8b-q4_k_m"
    assert request.messages == (USER_HELLO,)
    assert request.options is options


def test_chat_request_uses_default_options_when_none_are_given() -> None:
    """
    Omitting the options gives the same value as GenerationOptions().

    :returns: Nothing. Passes when the default options equal an empty set.
    :rtype: None
    """
    request = ChatRequest(model="qwen3-8b-q4_k_m", messages=(USER_HELLO,))
    assert request.options == GenerationOptions()


def test_chat_request_rejects_an_empty_message_list() -> None:
    """
    A request with no messages is invalid: the model has nothing to read.

    :returns: Nothing. Passes when ValueError mentioning messages is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="messages"):
        ChatRequest(model="qwen3-8b-q4_k_m", messages=())


@pytest.mark.parametrize("blank_model", ["", "   "])
def test_chat_request_rejects_a_blank_model_id(blank_model: str) -> None:
    """
    A model id that is empty or only whitespace is invalid.

    :param str blank_model: A blank model id, supplied by the parametrize
        table.
    :returns: Nothing. Passes when ValueError mentioning model is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="model"):
        ChatRequest(model=blank_model, messages=(USER_HELLO,))


def test_usage_accepts_zero_token_counts() -> None:
    """
    Zero tokens is a valid count, for example an empty completion.

    :returns: Nothing. Passes when both counts are stored as zero.
    :rtype: None
    """
    usage = Usage(prompt_tokens=0, completion_tokens=0)
    assert usage.prompt_tokens == 0
    assert usage.completion_tokens == 0


@pytest.mark.parametrize(
    ("build_usage", "field_name"),
    [
        pytest.param(
            lambda: Usage(prompt_tokens=-1, completion_tokens=0),
            "prompt_tokens",
            id="negative-prompt",
        ),
        pytest.param(
            lambda: Usage(prompt_tokens=0, completion_tokens=-1),
            "completion_tokens",
            id="negative-completion",
        ),
    ],
)
def test_usage_rejects_negative_token_counts(
    build_usage: Callable[[], Usage], field_name: str
) -> None:
    """
    A negative token count raises ValueError that names the bad field.

    :param Callable[[], Usage] build_usage: Builds a usage with one negative
        count, supplied by the parametrize table.
    :param str field_name: The field the error message must mention.
    :returns: Nothing. Passes when ValueError is raised and names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field_name):
        build_usage()


def test_timings_may_be_entirely_unknown() -> None:
    """
    Servers may omit timings, so every timing field can be None.

    :returns: Nothing. Passes when all three fields are None.
    :rtype: None
    """
    timings = Timings(prompt_tps=None, gen_tps=None, ttft=None)
    assert timings.prompt_tps is None
    assert timings.gen_tps is None
    assert timings.ttft is None


def test_ttft_seconds_converts_the_duration_and_keeps_unknown() -> None:
    """
    The time to first token is also given as float seconds, or None.

    :returns: Nothing. Passes when 250 ms is 0.25 and unknown is None.
    :rtype: None
    """
    known = Timings(None, None, timedelta(milliseconds=250))
    assert known.ttft_seconds == 0.25
    assert Timings(None, None, None).ttft_seconds is None


@pytest.mark.parametrize(
    ("build_timings", "field_name"),
    [
        pytest.param(
            lambda: Timings(prompt_tps=-1.0, gen_tps=None, ttft=None),
            "prompt_tps",
            id="negative-prompt-speed",
        ),
        pytest.param(
            lambda: Timings(prompt_tps=None, gen_tps=-1.0, ttft=None),
            "gen_tps",
            id="negative-generation-speed",
        ),
        pytest.param(
            lambda: Timings(
                prompt_tps=None, gen_tps=None, ttft=timedelta(seconds=-1)
            ),
            "ttft",
            id="negative-time-to-first-token",
        ),
    ],
)
def test_timings_reject_negative_values(
    build_timings: Callable[[], Timings], field_name: str
) -> None:
    """
    A negative speed or duration raises ValueError that names the bad field.

    :param Callable[[], Timings] build_timings: Builds timings with one
        negative value, supplied by the parametrize table.
    :param str field_name: The field the error message must mention.
    :returns: Nothing. Passes when ValueError is raised and names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field_name):
        build_timings()


def test_intermediate_chunk_carries_only_text() -> None:
    """
    A chunk that is not the last has no usage and no timings.

    :returns: Nothing. Passes when the chunk keeps its delta and both extras
        are None.
    :rtype: None
    """
    chunk = ChatChunk(delta="hel", done=False)
    assert chunk.delta == "hel"
    assert chunk.done is False
    assert chunk.usage is None
    assert chunk.timings is None


def test_chunk_carries_reasoning_apart_from_the_reply_text() -> None:
    """
    A chunk has no reasoning by default, and may carry some before the end.

    :returns: Nothing. Passes when the default is "" and a non-final chunk
        keeps reasoning next to an empty delta.
    :rtype: None
    """
    assert ChatChunk(delta="hi", done=False).reasoning == ""
    thinking = ChatChunk(delta="", done=False, reasoning="hmm")
    assert (thinking.delta, thinking.reasoning) == ("", "hmm")


def test_final_chunk_may_carry_usage_timings_and_an_empty_delta() -> None:
    """
    The last chunk can report usage and timings, and its text may be empty.

    :returns: Nothing. Passes when the final chunk keeps usage and timings.
    :rtype: None
    """
    chunk = ChatChunk(
        delta="", done=True, usage=SOME_USAGE, timings=SOME_TIMINGS
    )
    assert chunk.done is True
    assert chunk.usage == SOME_USAGE
    assert chunk.timings == SOME_TIMINGS


@pytest.mark.parametrize(
    "build_chunk",
    [
        pytest.param(
            lambda: ChatChunk(delta="x", done=False, usage=SOME_USAGE),
            id="usage-on-intermediate",
        ),
        pytest.param(
            lambda: ChatChunk(delta="x", done=False, timings=SOME_TIMINGS),
            id="timings-on-intermediate",
        ),
    ],
)
def test_chunk_rejects_usage_or_timings_before_the_last_chunk(
    build_chunk: Callable[[], ChatChunk],
) -> None:
    """
    Usage and timings belong to the last chunk only (plan section 3).

    :param Callable[[], ChatChunk] build_chunk: Builds an intermediate chunk
        that carries usage or timings, supplied by the parametrize table.
    :returns: Nothing. Passes when ValueError mentioning done is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="done"):
        build_chunk()


def test_chat_result_keeps_its_fields() -> None:
    """
    A result exposes the reply, model, usage, timings and finish reason.

    :returns: Nothing. Passes when every attribute matches the inputs.
    :rtype: None
    """
    result = ChatResult(
        message=ASSISTANT_HI,
        model="qwen3-8b-q4_k_m",
        usage=SOME_USAGE,
        timings=SOME_TIMINGS,
        finish_reason="stop",
    )
    assert result.message == ASSISTANT_HI
    assert result.model == "qwen3-8b-q4_k_m"
    assert result.usage == SOME_USAGE
    assert result.timings == SOME_TIMINGS
    assert result.finish_reason == "stop"


def test_chat_result_keeps_reasoning_apart_from_the_message() -> None:
    """
    A result has no reasoning by default, and holds it outside the message.

    :returns: Nothing. Passes when the default is "" and given reasoning does
        not change the message.
    :rtype: None
    """
    plain = ChatResult(ASSISTANT_HI, "m", None, None, None)
    thinking = ChatResult(ASSISTANT_HI, "m", None, None, None, "hmm")
    assert plain.reasoning == ""
    assert thinking.reasoning == "hmm"
    assert thinking.message == ASSISTANT_HI


def test_chat_result_allows_missing_usage_timings_and_finish_reason() -> None:
    """
    Servers may omit usage, timings and the finish reason.

    :returns: Nothing. Passes when the three optional fields are None.
    :rtype: None
    """
    result = ChatResult(
        message=ASSISTANT_HI,
        model="qwen3-8b-q4_k_m",
        usage=None,
        timings=None,
        finish_reason=None,
    )
    assert result.usage is None
    assert result.timings is None
    assert result.finish_reason is None


def test_chat_result_rejects_a_reply_that_is_not_from_the_assistant() -> None:
    """
    The reply message of a result must have the assistant role.

    :returns: Nothing. Passes when ValueError mentioning the role is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="assistant"):
        ChatResult(
            message=USER_HELLO,
            model="qwen3-8b-q4_k_m",
            usage=None,
            timings=None,
            finish_reason=None,
        )


def test_chat_result_rejects_a_blank_model_id() -> None:
    """
    A result must say which model produced it.

    :returns: Nothing. Passes when ValueError mentioning model is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="model"):
        ChatResult(
            message=ASSISTANT_HI,
            model=" ",
            usage=None,
            timings=None,
            finish_reason=None,
        )


def test_chat_entities_are_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the chat entities as its public API.

    :returns: Nothing. Passes when each name is in `__all__` and importable.
    :rtype: None
    """
    names = [
        "ChatChunk",
        "ChatRequest",
        "ChatResult",
        "GenerationOptions",
        "Message",
        "Role",
        "Timings",
        "Usage",
    ]
    for name in names:
        assert name in crisol.domain.__all__
        assert hasattr(crisol.domain, name)


def test_chunk_fingerprint_is_optional_and_last_chunk_only() -> None:
    """
    The server fingerprint is optional and belongs to the last chunk only.

    :returns: Nothing. Passes when the default is empty, the final chunk keeps
        a value and an intermediate chunk with one raises ValueError.
    :rtype: None
    """
    assert ChatChunk(delta="", done=True).server_fingerprint == ""
    final = ChatChunk(delta="", done=True, server_fingerprint="b1-abc")
    assert final.server_fingerprint == "b1-abc"
    with pytest.raises(ValueError, match="done"):
        ChatChunk(delta="x", done=False, server_fingerprint="b1-abc")


def test_tools_and_tool_calls_default_to_empty() -> None:
    """
    A request, a chunk and a result carry no tools or tool calls by default.

    :returns: Nothing. Passes when every default is the empty tuple.
    :rtype: None
    """
    request = ChatRequest(model="m", messages=(USER_HELLO,))
    assert request.tools == ()
    assert ChatChunk(delta="", done=True).tool_calls == ()
    result = ChatResult(ASSISTANT_HI, "m", None, None, "stop")
    assert result.tool_calls == ()


def test_a_tool_call_keeps_its_name_and_raw_arguments() -> None:
    """
    A tool call holds the function name and the arguments as JSON text.

    :returns: Nothing. Passes when both fields are kept unchanged.
    :rtype: None
    """
    call = ToolCall(name="get_weather", arguments_json='{"city": "Paris"}')
    assert call.name == "get_weather"
    assert call.arguments_json == '{"city": "Paris"}'


def test_chunk_tool_calls_belong_to_the_last_chunk_only() -> None:
    """
    Tool calls on a chunk that is not the last one are refused.

    :returns: Nothing. Passes when the final chunk keeps them and an
        intermediate chunk with them raises ValueError.
    :rtype: None
    """
    call = ToolCall(name="f", arguments_json="{}")
    final = ChatChunk(delta="", done=True, tool_calls=(call,))
    assert final.tool_calls == (call,)
    with pytest.raises(ValueError, match="done"):
        ChatChunk(delta="x", done=False, tool_calls=(call,))
