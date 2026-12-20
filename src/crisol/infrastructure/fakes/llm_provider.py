"""A scripted LLMProvider for tests and GPU-free demos."""

from collections.abc import Iterator, Mapping, Sequence

from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Message,
    Role,
    ToolCall,
    Usage,
)
from crisol.domain.errors import ModelNotFound, ProviderUnavailable

DEFAULT_REPLY = "Hello from the fake provider."


class FakeLLMProvider:
    """
    An `LLMProvider` that answers from a script instead of a model.

    The reply depends only on the request, never on call order, so repeating a
    request gives the same answer and `chat()` and `stream_chat()` agree.

    :ivar list[ChatRequest] requests: Every request received, in call order.
    """

    def __init__(
        self,
        known_models: Sequence[str] = ("fake-model",),
        replies: Mapping[str, str] | None = None,
        default_reply: str = DEFAULT_REPLY,
        chunk_size: int = 4,
        unavailable: bool = False,
        reasoning: str = "",
        fingerprint: str = "",
        tool_calls: Sequence[ToolCall] = (),
        finish_reason: str = "stop",
    ) -> None:
        """
        Build the fake.

        :param Sequence[str] known_models: Model ids it answers for.
        :param Mapping[str, str] | None replies: Scripted replies, keyed by
            the text of the last user message. None means no script.
        :param str default_reply: Reply for a message that is not scripted.
        :param int chunk_size: Characters per streamed chunk, at least 1.
        :param bool unavailable: When True, every call raises
            ProviderUnavailable, as if the server were down.
        :param str reasoning: Thinking text sent before every reply, apart
            from the reply text. Empty means the fake does not think.
        :param str fingerprint: Server build id put on the final chunk.
            Empty means the fake does not report one.
        :param Sequence[ToolCall] tool_calls: Calls the fake makes when a
            request offers tools. Empty means it never calls a tool.
        :param str finish_reason: The finish reason of every whole reply,
            such as "stop" or "length".
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If `chunk_size` is below 1.
        """
        if chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")
        self._known_models = tuple(known_models)
        self._replies = dict(replies or {})
        self._default_reply = default_reply
        self._chunk_size = chunk_size
        self._unavailable = unavailable
        self._reasoning = reasoning
        self._fingerprint = fingerprint
        self._tool_calls = tuple(tool_calls)
        self._finish_reason = finish_reason
        self.requests: list[ChatRequest] = []

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Return the whole scripted reply.

        :param ChatRequest request: The conversation and options.
        :returns: The reply, with word-count usage and the configured
            finish reason.
        :rtype: ChatResult
        :raises ProviderUnavailable: If the fake was built unavailable.
        :raises ModelNotFound: If the model is not in `known_models`.
        """
        self._check(request)
        reply = self._reply_for(request)
        return ChatResult(
            message=Message(Role.ASSISTANT, reply),
            model=request.model,
            usage=self._usage_for(request, reply),
            timings=None,
            finish_reason=self._finish_reason,
            reasoning=self._reasoning,
            tool_calls=self._tool_calls_for(request),
        )

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Return the scripted reply in chunks of `chunk_size` characters.

        Errors are raised by this call, not when the stream is first read.

        :param ChatRequest request: The conversation and options.
        :returns: Reasoning chunks (if any), text chunks, then one empty final
            chunk with `done=True`
            carrying the usage.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: If the fake was built unavailable.
        :raises ModelNotFound: If the model is not in `known_models`.
        """
        self._check(request)
        reply = self._reply_for(request)
        usage = self._usage_for(request, reply)
        return self._chunks(reply, usage, self._tool_calls_for(request))

    def _check(self, request: ChatRequest) -> None:
        """
        Raise the error this request should get, if any.

        :param ChatRequest request: The request to check.
        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the fake was built unavailable.
        :raises ModelNotFound: If the model is not in `known_models`.
        """
        self.requests.append(request)
        if self._unavailable:
            raise ProviderUnavailable("the fake provider is unavailable")
        if request.model not in self._known_models:
            raise ModelNotFound(request.model)

    def _reply_for(self, request: ChatRequest) -> str:
        """
        Pick the scripted reply for the last user message.

        :param ChatRequest request: The conversation.
        :returns: The scripted reply, or the default reply.
        :rtype: str
        """
        last_user_text = ""
        for message in request.messages:
            if message.role is Role.USER:
                last_user_text = message.content
        return self._replies.get(last_user_text, self._default_reply)

    def _tool_calls_for(self, request: ChatRequest) -> tuple[ToolCall, ...]:
        """
        Give the scripted tool calls when the request offers tools.

        :param ChatRequest request: The conversation.
        :returns: The scripted calls, or none when no tools were offered.
        :rtype: tuple[ToolCall, ...]
        """
        return self._tool_calls if request.tools else ()

    def _usage_for(self, request: ChatRequest, reply: str) -> Usage:
        """
        Count words as tokens: the prompt is all messages, the completion the
        reply.

        :param ChatRequest request: The conversation.
        :param str reply: The reply text.
        :returns: The usage.
        :rtype: Usage
        """
        prompt_words = sum(len(m.content.split()) for m in request.messages)
        return Usage(
            prompt_tokens=prompt_words,
            completion_tokens=len(reply.split()),
        )

    def _chunks(
        self, reply: str, usage: Usage, tool_calls: tuple[ToolCall, ...]
    ) -> Iterator[ChatChunk]:
        """
        Cut the reply into chunks and end with the final chunk.

        :param str reply: The reply text.
        :param Usage usage: Usage to put on the final chunk.
        :param tuple[ToolCall, ...] tool_calls: Calls for the final chunk.
        :returns: The chunks in order.
        :rtype: Iterator[ChatChunk]
        """
        size = self._chunk_size
        for start in range(0, len(self._reasoning), size):
            end = start + size
            piece = self._reasoning[start:end]
            yield ChatChunk(delta="", done=False, reasoning=piece)
        for start in range(0, len(reply), size):
            end = start + size
            yield ChatChunk(delta=reply[start:end], done=False)
        yield ChatChunk(
            delta="",
            done=True,
            usage=usage,
            server_fingerprint=self._fingerprint,
            tool_calls=tool_calls,
        )
