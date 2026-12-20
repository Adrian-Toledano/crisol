"""Tests for FakeLLMProvider, the scripted stand-in for a real model.

The contract suite (tests/contracts) already checks that the fake obeys the
LLMProvider port. These tests cover what is specific to the fake: how its
script is chosen, how it cuts a reply into chunks, and what usage it reports.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace

import pytest

import crisol.infrastructure.fakes
from crisol.domain.chat import ChatRequest, Message, Role, ToolCall
from crisol.domain.errors import ModelNotFound
from crisol.infrastructure.fakes.llm_provider import FakeLLMProvider

MODEL = "fake-model"


def ask(text: str, model: str = MODEL) -> ChatRequest:
    """
    Build a request with one user message.

    :param str text: The text of the user message.
    :param str model: The model id to ask.
    :returns: The request.
    :rtype: ChatRequest
    """
    return ChatRequest(model=model, messages=(Message(Role.USER, text),))


def test_fake_answers_with_the_scripted_reply_for_the_last_user_message() -> (
    None
):
    """
    A reply is looked up by the text of the last user message.

    :returns: Nothing. Passes when each question gets its own scripted reply.
    :rtype: None
    """
    provider = FakeLLMProvider(replies={"ping": "pong", "one": "two"})
    assert provider.chat(ask("ping")).message.content == "pong"
    assert provider.chat(ask("one")).message.content == "two"


def test_fake_records_the_requests_it_receives() -> None:
    """
    The fake keeps each request, so tests can check what was asked.

    :returns: Nothing. Passes when `chat` and `stream_chat` requests are
        both recorded in call order, with their `cache_prompt` value.
    :rtype: None
    """
    fake = FakeLLMProvider(known_models=(MODEL,))
    cold = replace(ask("a"), cache_prompt=False)
    fake.chat(cold)
    list(fake.stream_chat(ask("b")))
    assert [r.cache_prompt for r in fake.requests] == [False, True]
    assert fake.requests[0] == cold


def test_fake_uses_the_default_reply_for_an_unscripted_message() -> None:
    """
    A message with no scripted reply gets the default reply.

    :returns: Nothing. Passes when the default reply is returned.
    :rtype: None
    """
    provider = FakeLLMProvider(
        replies={"ping": "pong"}, default_reply="nothing scripted"
    )
    reply = provider.chat(ask("something else")).message.content
    assert reply == "nothing scripted"


def test_fake_gives_the_same_answer_every_time_for_the_same_request() -> None:
    """
    Repeating a request never changes the reply, so tests stay deterministic.

    :returns: Nothing. Passes when two calls return equal results.
    :rtype: None
    """
    provider = FakeLLMProvider()
    assert provider.chat(ask("hi")) == provider.chat(ask("hi"))


def test_fake_cuts_the_reply_into_chunks_of_the_given_size() -> None:
    """
    Streaming sends the reply in pieces of chunk_size characters, in order,
    then a final empty chunk marked done.

    :returns: Nothing. Passes when the chunk texts match the expected cuts.
    :rtype: None
    """
    provider = FakeLLMProvider(default_reply="abcdefgh", chunk_size=3)
    chunks = list(provider.stream_chat(ask("hi")))
    assert [chunk.delta for chunk in chunks] == ["abc", "def", "gh", ""]
    assert [chunk.done for chunk in chunks] == [False, False, False, True]


def test_fake_sends_only_the_final_chunk_for_an_empty_reply() -> None:
    """
    An empty reply still yields one chunk, the final one.

    :returns: Nothing. Passes when the stream is a single done chunk.
    :rtype: None
    """
    provider = FakeLLMProvider(default_reply="")
    chunks = list(provider.stream_chat(ask("hi")))
    assert len(chunks) == 1
    assert chunks[0].done is True
    assert chunks[0].delta == ""


def test_fake_reports_usage_as_word_counts_on_the_final_chunk() -> None:
    """
    Usage counts words: the prompt is every message, the completion the reply.

    :returns: Nothing. Passes when the final chunk and the chat result report
        the same word counts.
    :rtype: None
    """
    provider = FakeLLMProvider(default_reply="one two three")
    request = ChatRequest(
        model=MODEL,
        messages=(
            Message(Role.SYSTEM, "be brief"),
            Message(Role.USER, "say three words"),
        ),
    )
    final_chunk = list(provider.stream_chat(request))[-1]
    result = provider.chat(request)
    assert final_chunk.usage is not None
    assert final_chunk.usage.prompt_tokens == 5
    assert final_chunk.usage.completion_tokens == 3
    assert result.usage == final_chunk.usage


def test_fake_reports_stop_as_the_finish_reason_and_no_timings() -> None:
    """
    A fake finishes with "stop" and measures no speed.

    :returns: Nothing. Passes when the finish reason is "stop" and the
        timings are None.
    :rtype: None
    """
    result = FakeLLMProvider().chat(ask("hi"))
    assert result.finish_reason == "stop"
    assert result.timings is None


def test_fake_knows_only_the_models_it_was_given() -> None:
    """
    A model outside the known list is reported as not found.

    :returns: Nothing. Passes when the known model works and another raises
        ModelNotFound.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=("alpha",))
    assert provider.chat(ask("hi", model="alpha")).model == "alpha"
    with pytest.raises(ModelNotFound):
        provider.chat(ask("hi", model="beta"))


def test_fake_raises_when_the_stream_is_requested_not_when_it_is_read() -> (
    None
):
    """
    An unknown model fails at the stream_chat call, before any chunk is read.

    :returns: Nothing. Passes when calling stream_chat raises at once.
    :rtype: None
    """
    provider = FakeLLMProvider()
    with pytest.raises(ModelNotFound):
        provider.stream_chat(ask("hi", model="unknown"))


@pytest.mark.parametrize("bad_size", [0, -1])
def test_fake_rejects_a_chunk_size_below_one(bad_size: int) -> None:
    """
    Chunks must hold at least one character.

    :param int bad_size: An invalid chunk size, supplied by the parametrize
        table.
    :returns: Nothing. Passes when ValueError mentioning chunk_size is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="chunk_size"):
        FakeLLMProvider(chunk_size=bad_size)


def test_fake_is_exported_from_the_fakes_package() -> None:
    """
    The fakes package re-exports FakeLLMProvider.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    assert "FakeLLMProvider" in crisol.infrastructure.fakes.__all__
    assert crisol.infrastructure.fakes.FakeLLMProvider is FakeLLMProvider


def test_fake_can_think_before_it_answers() -> None:
    """
    With a reasoning script, chat() and stream_chat() carry it apart from the
    reply, and the thinking chunks come first.

    :returns: Nothing. Passes when the result and the chunks keep reasoning
        and text apart.
    :rtype: None
    """
    provider = FakeLLMProvider(
        default_reply="answer", reasoning="pondering", chunk_size=4
    )
    result = provider.chat(ask("hi"))
    chunks = list(provider.stream_chat(ask("hi")))
    assert result.reasoning == "pondering"
    assert result.message.content == "answer"
    assert "".join(c.reasoning for c in chunks) == "pondering"
    assert "".join(c.delta for c in chunks) == "answer"
    first_text = next(i for i, c in enumerate(chunks) if c.delta)
    assert all(c.reasoning for c in chunks[:first_text])


def test_fake_returns_its_tool_calls_only_when_tools_are_sent() -> None:
    """
    The scripted tool calls come back for a request with tools, on the
    result and on the final chunk only.

    :returns: Nothing. Passes when a request without tools gets none and a
        request with tools gets the scripted calls.
    :rtype: None
    """
    call = ToolCall("f", "{}")
    fake = FakeLLMProvider(tool_calls=(call,))
    plain = ask("hi")
    tooled = replace(plain, tools=("{}",))
    assert fake.chat(plain).tool_calls == ()
    assert fake.chat(tooled).tool_calls == (call,)
    chunks = list(fake.stream_chat(tooled))
    assert chunks[-1].tool_calls == (call,)
    assert all(chunk.tool_calls == () for chunk in chunks[:-1])
    assert fake.requests[-1].tools == ("{}",)
