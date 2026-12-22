"""The multi-turn chat use case.

A `ChatSession` keeps the conversation, resolves model aliases and talks to
the model through the `LLMProvider` and `ModelRegistry` ports only.
"""

from collections.abc import Generator

from crisol.application.chat_auto import ChatAutoRouter
from crisol.application.model_names import resolve_runtime_id
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
)
from crisol.domain.errors import ConfigError
from crisol.domain.models import ModelRole
from crisol.domain.ports import LLMProvider, ModelRegistry
from crisol.domain.routing import RouteDecision


class ChatSession:
    """
    One conversation with a model.

    The history changes only when an exchange completes: a failed call, a
    stream that breaks and a stream that is abandoned leave it as it was.

    :ivar tuple[Message, ...] messages: The system prompt (if any) followed
        by the completed turns.
    """

    def __init__(
        self,
        provider: LLMProvider,
        registry: ModelRegistry,
        system_prompt: str | None = None,
        options: GenerationOptions | None = None,
        router: ChatAutoRouter | None = None,
    ) -> None:
        """
        Build an empty session.

        :param LLMProvider provider: Where requests are sent.
        :param ModelRegistry registry: Resolves aliases and the default.
        :param str | None system_prompt: Text that leads every request, or
            None for no system message.
        :param GenerationOptions | None options: Sampling options for every
            request. None means the server defaults.
        :param ChatAutoRouter | None router: Chooses the model of each turn
            for `route`, or None when the session is not routed.
        :returns: Nothing.
        :rtype: None
        """
        self._provider = provider
        self._registry = registry
        self._system = self._system_messages(system_prompt)
        self._options = options or GenerationOptions()
        self._router = router
        self._turns: list[Message] = []

    @property
    def messages(self) -> tuple[Message, ...]:
        """
        The conversation so far, system prompt first.

        :returns: The system message (if any) and the completed turns.
        :rtype: tuple[Message, ...]
        """
        return self._system + tuple(self._turns)

    def route(self, text: str) -> RouteDecision:
        """
        Choose the model for the next user message from the routing rules.

        The history is shared by all models, so it is not touched.

        :param str text: What the user says next.
        :returns: The chosen alias and why.
        :rtype: RouteDecision
        :raises ConfigError: If the session has no router.
        """
        if self._router is None:
            raise ConfigError("this session has no routing policy")
        return self._router.choose(self.messages, text)

    def send(self, text: str, alias: str | None = None) -> ChatResult:
        """
        Send a user message and wait for the whole reply.

        :param str text: What the user says.
        :param str | None alias: Model alias. None means the registry default
            for the chat role.
        :returns: The reply. It is added to the history with the user text.
        :rtype: ChatResult
        :raises ModelNotFound: If the alias is unknown.
        :raises NoModelForRole: If no alias is given and no chat model exists.
        :raises ProviderError: If the provider fails. The history is kept.
        """
        user = Message(Role.USER, text)
        request = self._request(user, alias)
        result = self._provider.chat(request)
        self._turns.extend((user, result.message))
        return result

    def stream(
        self, text: str, alias: str | None = None
    ) -> Generator[ChatChunk]:
        """
        Send a user message and yield the reply piece by piece.

        The exchange is added to the history only after the last chunk has
        been read. Nothing is recorded if the stream fails or is closed.

        :param str text: What the user says.
        :param str | None alias: Model alias. None means the registry default
            for the chat role.
        :returns: The chunks, the last one with `done=True`.
        :rtype: Generator[ChatChunk]
        :raises ModelNotFound: If the alias is unknown.
        :raises NoModelForRole: If no alias is given and no chat model exists.
        :raises ProviderError: If the provider fails. The history is kept.
        """
        user = Message(Role.USER, text)
        request = self._request(user, alias)
        deltas: list[str] = []
        for chunk in self._provider.stream_chat(request):
            deltas.append(chunk.delta)
            if chunk.done:
                reply = Message(Role.ASSISTANT, "".join(deltas))
                self._turns.extend((user, reply))
            yield chunk

    def _request(self, user: Message, alias: str | None) -> ChatRequest:
        """
        Build the request for the next exchange.

        :param Message user: The new user message.
        :param str | None alias: Model alias, or None for the default.
        :returns: The request with the history and the new message.
        :rtype: ChatRequest
        :raises ModelNotFound: If the alias is unknown.
        :raises NoModelForRole: If there is no default chat model.
        """
        return ChatRequest(
            model=self._runtime_id(alias),
            messages=(*self.messages, user),
            options=self._options,
        )

    def _runtime_id(self, alias: str | None) -> str:
        """
        Turn an alias, or the chat default, into a runtime model id.

        :param str | None alias: Model alias, or None for the default.
        :returns: The runtime id.
        :rtype: str
        :raises ModelNotFound: If the alias is unknown.
        :raises NoModelForRole: If there is no default chat model.
        """
        if alias is None:
            return self._registry.default_for(ModelRole.CHAT).runtime_id
        return resolve_runtime_id(self._registry, alias)

    @staticmethod
    def _system_messages(system_prompt: str | None) -> tuple[Message, ...]:
        """
        Wrap the system prompt as a message tuple.

        :param str | None system_prompt: The prompt, or None.
        :returns: One system message, or an empty tuple.
        :rtype: tuple[Message, ...]
        """
        if system_prompt is None:
            return ()
        return (Message(Role.SYSTEM, system_prompt),)
