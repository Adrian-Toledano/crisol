"""Contract tests for the LLMProvider port (plan section 3, Since 0.1).

Each test states one invariant from the port docstring and runs against every
implementation in `PROVIDER_FACTORIES`. An implementation that passes can be
swapped for any other without the application layer noticing.

The file is ordered constants, functions, then tests.
"""

import json
from dataclasses import replace

import pytest

from crisol.domain.chat import (
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
    ToolCall,
)
from crisol.domain.errors import ModelNotFound, ProviderUnavailable
from tests.contracts.harness import ProviderHarness

pytestmark = pytest.mark.contract

DETERMINISTIC_OPTIONS = GenerationOptions(
    temperature=0.0, seed=7, max_tokens=32
)


def build_request(model: str) -> ChatRequest:
    """
    Build a one-question request with deterministic sampling options.

    :param str model: The model id to ask.
    :returns: A request with a single user message.
    :rtype: ChatRequest
    """
    return ChatRequest(
        model=model,
        messages=(Message(Role.USER, "Say hello."),),
        options=DETERMINISTIC_OPTIONS,
    )


def test_chat_returns_a_reply_from_the_assistant(
    harness: ProviderHarness,
) -> None:
    """
    chat() answers a known model with an assistant message and a reason.

    The text is not checked: a reasoning model may spend a small token budget
    on thinking, which the provider does not return as text.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when the reply has the assistant role and says
        why generation ended.
    :rtype: None
    """
    result = harness.provider.chat(build_request(harness.model))
    assert result.message.role is Role.ASSISTANT
    assert result.finish_reason is not None


def test_streamed_text_equals_the_chat_text(
    harness: ProviderHarness,
) -> None:
    """
    The concatenated deltas of stream_chat() equal the text of chat().

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when both calls produce the same text for the
        same deterministic request.
    :rtype: None
    """
    request = build_request(harness.model)
    chat_text = harness.provider.chat(request).message.content
    chunks = list(harness.provider.stream_chat(request))
    assert "".join(chunk.delta for chunk in chunks) == chat_text


def test_reasoning_never_leaks_into_the_reply_text(
    harness: ProviderHarness,
) -> None:
    """
    The model's thinking, when there is any, is not part of the reply text.

    Whether the model thinks is not asserted (a real one may or may not), so
    the checks run only on the reasoning that is actually present.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when no reasoning text appears inside the text
        of chat() or of the streamed deltas, and the streamed reasoning
        equals the reasoning of chat().
    :rtype: None
    """
    request = build_request(harness.model)
    result = harness.provider.chat(request)
    chunks = list(harness.provider.stream_chat(request))
    streamed_text = "".join(chunk.delta for chunk in chunks)
    streamed_reasoning = "".join(chunk.reasoning for chunk in chunks)
    assert streamed_reasoning == result.reasoning
    if result.reasoning:
        assert result.reasoning not in result.message.content
        assert result.reasoning not in streamed_text


def test_stream_chat_yields_at_least_one_chunk(
    harness: ProviderHarness,
) -> None:
    """
    A stream is never empty.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when the stream has one or more chunks.
    :rtype: None
    """
    chunks = list(harness.provider.stream_chat(build_request(harness.model)))
    assert len(chunks) >= 1


def test_only_the_last_chunk_is_marked_done(
    harness: ProviderHarness,
) -> None:
    """
    Exactly the last chunk has done=True.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when every chunk but the last has done=False and
        the last has done=True.
    :rtype: None
    """
    chunks = list(harness.provider.stream_chat(build_request(harness.model)))
    assert [chunk.done for chunk in chunks[:-1]] == [False] * (len(chunks) - 1)
    assert chunks[-1].done is True


def test_chat_raises_model_not_found_for_an_unknown_model(
    harness: ProviderHarness,
) -> None:
    """
    chat() reports an unknown model as ModelNotFound and names the model.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when ModelNotFound is raised for the model.
    :rtype: None
    """
    with pytest.raises(ModelNotFound) as raised:
        harness.provider.chat(build_request(harness.unknown_model))
    assert raised.value.model == harness.unknown_model


def test_stream_chat_raises_model_not_found_for_an_unknown_model(
    harness: ProviderHarness,
) -> None:
    """
    stream_chat() reports an unknown model as ModelNotFound.

    The error may be raised when the stream is created or when it is first
    read, so the test consumes the stream.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when ModelNotFound is raised for the model.
    :rtype: None
    """
    request = build_request(harness.unknown_model)
    with pytest.raises(ModelNotFound) as raised:
        list(harness.provider.stream_chat(request))
    assert raised.value.model == harness.unknown_model


def test_chat_raises_provider_unavailable_when_unreachable(
    harness: ProviderHarness,
) -> None:
    """
    chat() reports an unreachable server as ProviderUnavailable.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    unreachable = harness.make_unreachable()
    with pytest.raises(ProviderUnavailable):
        unreachable.chat(build_request(harness.model))


def test_stream_chat_raises_provider_unavailable_when_unreachable(
    harness: ProviderHarness,
) -> None:
    """
    stream_chat() reports an unreachable server as ProviderUnavailable.

    The error may be raised when the stream is created or when it is first
    read, so the test consumes the stream.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    unreachable = harness.make_unreachable()
    with pytest.raises(ProviderUnavailable):
        list(unreachable.stream_chat(build_request(harness.model)))


def test_the_final_chunk_has_a_text_server_fingerprint(
    harness: ProviderHarness,
) -> None:
    """
    The server fingerprint is text on the last chunk, empty when unknown.

    The value is opaque: no format is checked. When the harness sets the
    server to report a known value, that exact value must arrive, so an
    implementation that always returns "" fails.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when the last chunk's fingerprint is a str,
        equal to the one the server reports when it is known, and the
        earlier chunks have none.
    :rtype: None
    """
    chunks = list(harness.provider.stream_chat(build_request(harness.model)))
    assert isinstance(chunks[-1].server_fingerprint, str)
    if harness.fingerprint is not None:
        assert chunks[-1].server_fingerprint == harness.fingerprint
    assert all(chunk.server_fingerprint == "" for chunk in chunks[:-1])


def test_a_request_with_the_prompt_cache_off_is_accepted(
    harness: ProviderHarness,
) -> None:
    """
    `cache_prompt=False` is a valid request for every implementation.

    The cache is a speed matter, not a text one, so only the shape of the
    answer is checked.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when chat and stream_chat both answer, the
        stream ends with a done chunk, and the reply is from the assistant.
    :rtype: None
    """
    request = replace(build_request(harness.model), cache_prompt=False)
    result = harness.provider.chat(request)
    chunks = list(harness.provider.stream_chat(request))
    assert result.message.role is Role.ASSISTANT
    assert chunks[-1].done


WEATHER_TOOL = json.dumps(
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "parameters": {"type": "object", "properties": {}},
        },
    }
)


def build_tool_request(model: str) -> ChatRequest:
    """
    Build a request that offers one tool.

    :param str model: The model id to ask.
    :returns: The deterministic request with `tools` set.
    :rtype: ChatRequest
    """
    return replace(build_request(model), tools=(WEATHER_TOOL,))


def test_a_request_with_tools_is_accepted(
    harness: ProviderHarness,
) -> None:
    """
    `tools` is a valid part of a request for every implementation.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when chat and stream_chat both answer, the
        reply is from the assistant and the stream ends with a done chunk.
    :rtype: None
    """
    request = build_tool_request(harness.model)
    result = harness.provider.chat(request)
    chunks = list(harness.provider.stream_chat(request))
    assert result.message.role is Role.ASSISTANT
    assert chunks[-1].done


def test_tool_calls_come_back_on_the_final_chunk_only(
    harness: ProviderHarness,
) -> None:
    """
    The tool calls the model made are on the last chunk, never earlier.

    Whether a live model calls the tool is not asserted; when the harness
    knows what the server is set to return, that exact value must arrive.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when only the last chunk has tool calls, and
        chat() and the stream agree, equal to the expected ones when known.
    :rtype: None
    """
    request = build_tool_request(harness.model)
    result = harness.provider.chat(request)
    chunks = list(harness.provider.stream_chat(request))
    assert all(chunk.tool_calls == () for chunk in chunks[:-1])
    assert all(isinstance(c, ToolCall) for c in chunks[-1].tool_calls)
    if harness.tool_calls is not None:
        assert chunks[-1].tool_calls == harness.tool_calls
        assert result.tool_calls == harness.tool_calls


def test_no_tool_calls_when_no_tools_were_offered(
    harness: ProviderHarness,
) -> None:
    """
    A request without tools gets no tool calls back.

    :param ProviderHarness harness: The implementation under test.
    :returns: Nothing. Passes when chat() and the final chunk have none.
    :rtype: None
    """
    request = build_request(harness.model)
    chunks = list(harness.provider.stream_chat(request))
    assert harness.provider.chat(request).tool_calls == ()
    assert chunks[-1].tool_calls == ()
