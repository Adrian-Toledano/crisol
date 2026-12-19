"""Tests for the ChatSession use case (plan section 3, Phase 1).

The session is built on the two ports only. The tests use the scripted fake
provider and the in-memory registry, so they never assert on model text.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Iterator

import pytest

from crisol.application.chat_session import ChatSession
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
)
from crisol.domain.errors import (
    ModelNotFound,
    NoModelForRole,
    ProviderUnavailable,
)
from crisol.domain.models import ModelRole, ModelSpec, Preset
from crisol.infrastructure.fakes.llm_provider import FakeLLMProvider
from crisol.infrastructure.fakes.registry import InMemoryRegistry

RUNTIME_IDS = ("runtime-chat", "runtime-code")
SPECS = (
    ModelSpec("coder", "runtime-code", frozenset({ModelRole.CODE}), None),
    ModelSpec("talker", "runtime-chat", frozenset({ModelRole.CHAT}), None),
)
REPLIES = {"one": "reply one", "two": "reply two"}
SYSTEM_PROMPT = "be brief"


class SpyProvider:
    """
    Wraps a provider and records every request it receives.

    :ivar list[ChatRequest] requests: The requests, in call order.
    """

    def __init__(self, inner: FakeLLMProvider) -> None:
        """
        Build the spy.

        :param FakeLLMProvider inner: The provider to delegate to.
        :returns: Nothing.
        :rtype: None
        """
        self._inner = inner
        self.requests: list[ChatRequest] = []

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Record the request and delegate.

        :param ChatRequest request: The request.
        :returns: The inner reply.
        :rtype: ChatResult
        """
        self.requests.append(request)
        return self._inner.chat(request)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and delegate.

        :param ChatRequest request: The request.
        :returns: The inner chunks.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        return self._inner.stream_chat(request)


class BrokenStreamProvider:
    """
    A provider whose stream yields one chunk and then fails.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Always fail.

        :param ChatRequest request: The request.
        :returns: Never.
        :rtype: ChatResult
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable(f"{request.model} is down")

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Yield one chunk, then fail.

        :param ChatRequest request: The request.
        :returns: A stream that breaks after its first chunk.
        :rtype: Iterator[ChatChunk]
        """
        return self._broken(request.model)

    def _broken(self, model: str) -> Iterator[ChatChunk]:
        """
        Yield one chunk, then raise.

        :param str model: The model id, named in the error.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: After the first chunk.
        """
        yield ChatChunk(delta="par", done=False)
        raise ProviderUnavailable(f"{model} dropped")


class UnfinishedStreamProvider:
    """
    A provider whose stream ends without a chunk that has `done=True`.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Always fail: only the stream is used.

        :param ChatRequest request: The request.
        :returns: Never.
        :rtype: ChatResult
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable(f"{request.model} is down")

    def stream_chat(self, _request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Yield two text chunks and stop.

        :param ChatRequest _request: The request, ignored.
        :returns: A stream with no final chunk.
        :rtype: Iterator[ChatChunk]
        """
        return iter(
            (ChatChunk("a", False), ChatChunk("b", False)),
        )


def make_spy(unavailable: bool = False, reasoning: str = "") -> SpyProvider:
    """
    Build a spy over a fake that knows the runtime ids.

    :param bool unavailable: Whether the fake is down.
    :param str reasoning: Thinking text the fake sends before each reply.
    :returns: The spy.
    :rtype: SpyProvider
    """
    fake = FakeLLMProvider(
        known_models=RUNTIME_IDS,
        replies=REPLIES,
        unavailable=unavailable,
        reasoning=reasoning,
    )
    return SpyProvider(fake)


def make_session(
    provider: SpyProvider | BrokenStreamProvider | UnfinishedStreamProvider,
    system_prompt: str | None = None,
    options: GenerationOptions | None = None,
) -> ChatSession:
    """
    Build a session over the given provider and the test registry.

    :param SpyProvider | BrokenStreamProvider | UnfinishedStreamProvider
        provider: The provider.
    :param str | None system_prompt: Optional system prompt.
    :param GenerationOptions | None options: Optional sampling options.
    :returns: The session.
    :rtype: ChatSession
    """
    return ChatSession(
        provider,
        InMemoryRegistry(SPECS),
        system_prompt=system_prompt,
        options=options or GenerationOptions(),
    )


def test_send_returns_the_reply_and_keeps_both_messages() -> None:
    """
    A completed exchange adds the user and the assistant message.

    :returns: Nothing. Passes when the history is user then assistant.
    :rtype: None
    """
    session = make_session(make_spy())

    result = session.send("one")

    assert result.message.content == "reply one"
    assert session.messages == (
        Message(Role.USER, "one"),
        Message(Role.ASSISTANT, "reply one"),
    )


def test_chat_requests_keep_the_prompt_cache_on() -> None:
    """
    Normal chat never turns the prompt cache off.

    :returns: Nothing. Passes when every request has `cache_prompt` True.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy)

    session.send("one")
    session.send("two")

    assert [r.cache_prompt for r in spy.requests] == [True, True]


def test_second_turn_sends_the_whole_history() -> None:
    """
    The request of turn two carries turn one and the new user message.

    :returns: Nothing. Passes when the provider saw all three messages.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy)

    session.send("one")
    session.send("two")

    assert spy.requests[1].messages == (
        Message(Role.USER, "one"),
        Message(Role.ASSISTANT, "reply one"),
        Message(Role.USER, "two"),
    )


def test_system_prompt_is_first_and_never_duplicated() -> None:
    """
    The system prompt leads every request exactly once across turns.

    :returns: Nothing. Passes when one system message is first in turn two.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy, system_prompt=SYSTEM_PROMPT)

    session.send("one")
    session.send("two")

    last = spy.requests[1].messages
    systems = [m for m in last if m.role is Role.SYSTEM]
    assert last[0] == Message(Role.SYSTEM, SYSTEM_PROMPT)
    assert len(systems) == 1
    assert len(last) == 4
    assert session.messages[0] == Message(Role.SYSTEM, SYSTEM_PROMPT)


def test_no_system_message_without_a_system_prompt() -> None:
    """
    A session without a system prompt sends no system message.

    :returns: Nothing. Passes when the first message is the user's.
    :rtype: None
    """
    spy = make_spy()

    make_session(spy).send("one")

    assert spy.requests[0].messages[0].role is Role.USER


def test_alias_is_resolved_to_the_runtime_id() -> None:
    """
    A given alias becomes its runtime id in the request.

    :returns: Nothing. Passes when the request model is the runtime id.
    :rtype: None
    """
    spy = make_spy()

    make_session(spy).send("one", alias="coder")

    assert spy.requests[0].model == "runtime-code"


def test_default_model_is_the_chat_role_default() -> None:
    """
    Without an alias the registry default for the chat role is used.

    :returns: Nothing. Passes when the request model is the chat model, not
        the first listed spec.
    :rtype: None
    """
    spy = make_spy()

    make_session(spy).send("one")

    assert spy.requests[0].model == "runtime-chat"


def test_unknown_alias_raises_and_leaves_history_unchanged() -> None:
    """
    An unknown alias raises ModelNotFound before anything is sent.

    :returns: Nothing. Passes when the error propagates, nothing was sent and
        the history is empty.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy)

    with pytest.raises(ModelNotFound):
        session.send("one", alias="nope")

    assert spy.requests == []
    assert session.messages == ()


def test_no_chat_model_raises_no_model_for_role() -> None:
    """
    With no alias and no chat model the registry error propagates.

    :returns: Nothing. Passes when NoModelForRole is raised.
    :rtype: None
    """
    only_code = (SPECS[0],)
    session = ChatSession(make_spy(), InMemoryRegistry(only_code))

    with pytest.raises(NoModelForRole):
        session.send("one")


def test_options_are_passed_through() -> None:
    """
    The session options reach the request unchanged.

    :returns: Nothing. Passes for both send and stream.
    :rtype: None
    """
    options = GenerationOptions(temperature=0.3, seed=7)
    spy = make_spy()
    session = make_session(spy, options=options)

    session.send("one")
    list(session.stream("two"))

    assert [r.options for r in spy.requests] == [options, options]


def test_stream_yields_chunks_and_records_the_joined_text() -> None:
    """
    A finished stream adds the user message and the joined assistant text.

    :returns: Nothing. Passes when the chunks end with done and the history
        holds the concatenated deltas.
    :rtype: None
    """
    session = make_session(make_spy())

    chunks = list(session.stream("one"))

    assert len(chunks) > 1
    assert chunks[-1].done
    assert session.messages == (
        Message(Role.USER, "one"),
        Message(Role.ASSISTANT, "".join(c.delta for c in chunks)),
    )


def test_stream_records_nothing_until_it_finishes() -> None:
    """
    While a stream is half read the history is still unchanged.

    :returns: Nothing. Passes when the history is empty after one chunk and
        complete after the rest.
    :rtype: None
    """
    session = make_session(make_spy())

    stream = session.stream("one")
    next(stream)
    assert session.messages == ()
    list(stream)

    assert len(session.messages) == 2


def test_abandoned_stream_records_nothing() -> None:
    """
    Closing a stream early leaves the history unchanged.

    :returns: Nothing. Passes when the history is empty after close.
    :rtype: None
    """
    session = make_session(make_spy())

    stream = session.stream("one")
    next(stream)
    stream.close()

    assert session.messages == ()


def test_stream_that_breaks_records_nothing_and_raises() -> None:
    """
    A stream failing midway does not record a partial reply.

    :returns: Nothing. Passes when the error propagates and the history is
        empty.
    :rtype: None
    """
    session = make_session(BrokenStreamProvider())

    with pytest.raises(ProviderUnavailable):
        list(session.stream("one"))

    assert session.messages == ()


def test_provider_failure_on_send_leaves_history_unchanged() -> None:
    """
    A provider error on send propagates and adds no dangling user message.

    :returns: Nothing. Passes when the error propagates, the history is
        empty and the next send works with a single user message.
    :rtype: None
    """
    spy = make_spy(unavailable=True)
    session = make_session(spy)

    with pytest.raises(ProviderUnavailable):
        session.send("one")
    with pytest.raises(ProviderUnavailable):
        list(session.stream("one"))

    assert session.messages == ()
    assert spy.requests[1].messages == (Message(Role.USER, "one"),)


def test_reset_clears_the_turns_but_keeps_the_system_prompt() -> None:
    """
    Reset forgets the conversation and keeps the system prompt.

    :returns: Nothing. Passes when only the system message remains and the
        next request has it once, first.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy, system_prompt=SYSTEM_PROMPT)
    session.send("one")

    session.reset()

    assert session.messages == (Message(Role.SYSTEM, SYSTEM_PROMPT),)
    session.send("two")
    assert spy.requests[1].messages == (
        Message(Role.SYSTEM, SYSTEM_PROMPT),
        Message(Role.USER, "two"),
    )


def test_stream_without_a_final_chunk_records_nothing() -> None:
    """
    A stream that ends without `done` is incomplete, so nothing is kept.

    :returns: Nothing. Passes when every chunk is yielded and the history
        stays empty.
    :rtype: None
    """
    session = make_session(UnfinishedStreamProvider())

    chunks = list(session.stream("one"))

    assert [c.delta for c in chunks] == ["a", "b"]
    assert session.messages == ()


def test_an_empty_alias_is_not_the_default() -> None:
    """
    An empty alias is an alias that does not exist, not "use the default".

    :returns: Nothing. Passes when ModelNotFound is raised and no request
        reaches the provider.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy)

    with pytest.raises(ModelNotFound):
        session.send("one", "")

    assert spy.requests == []


def test_an_empty_system_prompt_is_still_a_system_message() -> None:
    """
    Only None means "no system prompt"; an empty one is sent as given.

    :returns: Nothing. Passes when the history starts with an empty system
        message.
    :rtype: None
    """
    session = make_session(make_spy(), system_prompt="")

    assert session.messages == (Message(Role.SYSTEM, ""),)


@pytest.mark.parametrize("text", ["  padded  ", "line\n", ""])
def test_user_text_is_sent_and_kept_verbatim(text: str) -> None:
    """
    The session does not strip or alter what the user said.

    :param str text: The user text, from the parametrize table.
    :returns: Nothing. Passes when the request and the history hold the
        exact text.
    :rtype: None
    """
    spy = make_spy()
    session = make_session(spy)

    session.send(text)

    assert spy.requests[0].messages[-1] == Message(Role.USER, text)
    assert session.messages[0] == Message(Role.USER, text)


def test_send_keeps_the_reasoning_out_of_the_history() -> None:
    """
    The thinking of a reply is returned but never stored or sent back.

    :returns: Nothing. Passes when the result has the reasoning, the history
        holds only the reply, and the next request carries no reasoning.
    :rtype: None
    """
    spy = make_spy(reasoning="secret thought")
    session = make_session(spy)
    result = session.send("one")
    session.send("two")
    assert result.reasoning == "secret thought"
    assert session.messages[1] == Message(Role.ASSISTANT, "reply one")
    sent = [m.content for m in spy.requests[1].messages]
    assert not any("secret thought" in text for text in sent)


def test_stream_keeps_the_reasoning_out_of_the_history() -> None:
    """
    Streamed thinking chunks are yielded but not joined into the reply.

    :returns: Nothing. Passes when the chunks carry the reasoning and the
        history holds only the reply text.
    :rtype: None
    """
    session = make_session(make_spy(reasoning="secret thought"))
    chunks = list(session.stream("one"))
    assert "".join(c.reasoning for c in chunks) == "secret thought"
    assert session.messages == (
        Message(Role.USER, "one"),
        Message(Role.ASSISTANT, "reply one"),
    )


def test_preset_id_is_sent_whole() -> None:
    """
    `<alias>:<preset>` is sent to the provider as the full preset id.

    :returns: Nothing. Passes when the request model is the preset id.
    :rtype: None
    """
    spec = ModelSpec(
        "talker",
        "runtime-chat",
        frozenset({ModelRole.CHAT}),
        None,
        presets=(Preset("long", (), None),),
    )
    spy = SpyProvider(
        FakeLLMProvider(known_models=("runtime-chat:long",), replies=REPLIES)
    )
    session = ChatSession(spy, InMemoryRegistry((spec,)))

    session.send("one", alias="talker:long")

    assert spy.requests[0].model == "runtime-chat:long"
