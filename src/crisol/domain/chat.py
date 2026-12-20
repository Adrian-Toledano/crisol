"""Chat entities: the vocabulary of talking to a language model.

Every entity is a frozen dataclass that validates itself when it is built, so
an invalid value can never reach the application layer. This module uses only
the standard library (ADR-0002, ADR-0008).
"""

from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum


class Role(StrEnum):
    """
    Who wrote a message. The values are the strings of the OpenAI contract.
    """

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True, slots=True)
class Message:
    """
    One message of a conversation.

    :ivar Role role: Who wrote the message.
    :ivar str content: The text of the message. It may be empty.
    """

    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    """
    Sampling options for one request. None means "use the server default".

    :ivar float | None temperature: Randomness, zero or greater.
    :ivar float | None top_p: Nucleus sampling, above 0 and at most 1.
    :ivar int | None max_tokens: Longest reply allowed, at least 1.
    :ivar int | None seed: Seed for reproducible sampling. Any integer.
    :ivar tuple[str, ...] stop: Strings that end generation. None may be empty.
    :ivar bool | None think: False asks a reasoning model not to think, None
        leaves the server default. True asks it to think; the CLI never sets
        True, and the wire layer sends the switch for True like for False.
    """

    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    seed: int | None = None
    stop: tuple[str, ...] = ()
    think: bool | None = None

    def __post_init__(self) -> None:
        """
        Validate the options.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is out of range. The message names the
            field.
        """
        if self.temperature is not None and self.temperature < 0:
            raise ValueError("temperature must be 0 or greater")
        if self.top_p is not None and not 0 < self.top_p <= 1:
            raise ValueError("top_p must be above 0 and at most 1")
        if self.max_tokens is not None and self.max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")
        if any(word == "" for word in self.stop):
            raise ValueError("stop must not contain an empty string")


@dataclass(frozen=True, slots=True)
class ToolCall:
    """
    One function call the model asked for.

    :ivar str name: The function name.
    :ivar str arguments_json: The arguments as the raw JSON text the model
        wrote. The domain does not parse it.
    """

    name: str
    arguments_json: str


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """
    A request to generate the next reply of a conversation.

    The model is a concrete runtime model id. Aliases are resolved in the
    application layer. There is no residency field: how long a model stays
    loaded is runtime policy (ADR-0005).

    :ivar str model: The runtime model id. Not blank.
    :ivar tuple[Message, ...] messages: The conversation so far. Not empty.
    :ivar GenerationOptions options: Sampling options.
    :ivar bool cache_prompt: True (the default) lets the server reuse the
        cached prompt of an earlier request. False asks it to process the
        whole prompt again; only the bench sets it, so repeats measure
        prompt eval and not the cache.
    :ivar tuple[str, ...] tools: Tools the model may call, one JSON text per
        OpenAI tool schema. Empty (the default) offers none.
    """

    model: str
    messages: tuple[Message, ...]
    options: GenerationOptions = field(default_factory=GenerationOptions)
    cache_prompt: bool = True
    tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the request.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the model is blank or there are no messages.
        """
        if not self.model.strip():
            raise ValueError("model must not be blank")
        if not self.messages:
            raise ValueError("messages must not be empty")


@dataclass(frozen=True, slots=True)
class Usage:
    """
    Token counts reported by the server.

    :ivar int prompt_tokens: Tokens in the prompt, zero or greater.
    :ivar int completion_tokens: Tokens generated, zero or greater.
    """

    prompt_tokens: int
    completion_tokens: int

    def __post_init__(self) -> None:
        """
        Validate the counts.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a count is negative. The message names the
            field.
        """
        if self.prompt_tokens < 0:
            raise ValueError("prompt_tokens must be 0 or greater")
        if self.completion_tokens < 0:
            raise ValueError("completion_tokens must be 0 or greater")


@dataclass(frozen=True, slots=True)
class Timings:
    """
    Speed measurements. A field is None when the server omits it.

    :ivar float | None prompt_tps: Prompt processing speed in tokens per
        second, zero or greater.
    :ivar float | None gen_tps: Generation speed in tokens per second, zero or
        greater.
    :ivar timedelta | None ttft: Time the server spent processing the
        prompt (llama-server's `prompt_ms`), not negative. It is not the
        wall time to the first token and leaves out the model load time.
    """

    prompt_tps: float | None
    gen_tps: float | None
    ttft: timedelta | None

    def __post_init__(self) -> None:
        """
        Validate the measurements.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is negative. The message names the
            field.
        """
        if self.prompt_tps is not None and self.prompt_tps < 0:
            raise ValueError("prompt_tps must be 0 or greater")
        if self.gen_tps is not None and self.gen_tps < 0:
            raise ValueError("gen_tps must be 0 or greater")
        if self.ttft is not None and self.ttft < timedelta(0):
            raise ValueError("ttft must not be negative")

    @property
    def ttft_seconds(self) -> float | None:
        """
        Give the prompt processing time in seconds.

        :returns: The seconds, or None when the server omitted it.
        :rtype: float | None
        """
        return None if self.ttft is None else self.ttft.total_seconds()


@dataclass(frozen=True, slots=True)
class ChatChunk:
    """
    One piece of a streamed reply.

    :ivar str delta: New text in this chunk. It may be empty.
    :ivar bool done: True only for the last chunk.
    :ivar Usage | None usage: Token counts. Only the last chunk may have them.
    :ivar Timings | None timings: Speeds. Only the last chunk may have them.
    :ivar str reasoning: New thinking text, apart from the reply. It may be
        empty and it is never part of `delta`.
    :ivar str server_fingerprint: Opaque id of the server build, from the
        OpenAI `system_fingerprint`. Empty when unknown. Only the last chunk
        may have it.
    :ivar tuple[ToolCall, ...] tool_calls: The calls the model made. Only the
        last chunk may have them.
    """

    delta: str
    done: bool
    usage: Usage | None = None
    timings: Timings | None = None
    reasoning: str = ""
    server_fingerprint: str = ""
    tool_calls: tuple[ToolCall, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the chunk.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If usage, timings, the fingerprint or tool calls
            are set
            while done is False.
        """
        has_extras = (
            self.usage is not None
            or self.timings is not None
            or bool(self.server_fingerprint)
            or bool(self.tool_calls)
        )
        if has_extras and not self.done:
            raise ValueError(
                "usage, timings, fingerprint and tool calls need done=True"
            )


@dataclass(frozen=True, slots=True)
class ChatResult:
    """
    A complete reply.

    :ivar Message message: The reply. Its role must be the assistant.
    :ivar str model: The model that produced it. Not blank.
    :ivar Usage | None usage: Token counts, if the server reported them.
    :ivar Timings | None timings: Speeds, if the server reported them.
    :ivar str | None finish_reason: Why generation ended, for example "stop".
    :ivar str reasoning: The model's thinking text, apart from the reply.
        Empty when the model did not think. It is never part of `message`.
    :ivar tuple[ToolCall, ...] tool_calls: The calls the model made. Empty
        when it made none.
    """

    message: Message
    model: str
    usage: Usage | None
    timings: Timings | None
    finish_reason: str | None
    reasoning: str = ""
    tool_calls: tuple[ToolCall, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the result.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the reply is not from the assistant or the
            model is blank.
        """
        if self.message.role is not Role.ASSISTANT:
            raise ValueError("message must have the assistant role")
        if not self.model.strip():
            raise ValueError("model must not be blank")
