"""The per-turn model choice of `crisol chat --model auto` (ADR-0038).

It asks the runtime which model is loaded, applies the routing rules and
returns the decision. It sends nothing: the chat session does that.
"""

from collections.abc import Sequence

from crisol.application.model_router import choose_model
from crisol.domain.chat import Message, Role
from crisol.domain.errors import ProviderError
from crisol.domain.ports import ModelRegistry, ModelRuntime
from crisol.domain.routing import RouteDecision, RoutePolicy

AUTO_MODEL = "auto"


class AutoRouter:
    """
    Choose a model for each user turn.
    """

    def __init__(
        self,
        policy: RoutePolicy,
        runtime: ModelRuntime,
        registry: ModelRegistry,
    ) -> None:
        """
        Build the router.

        :param RoutePolicy policy: The routing policy.
        :param ModelRuntime runtime: Tells which model is loaded.
        :param ModelRegistry registry: Maps a runtime id to its alias.
        :returns: Nothing.
        :rtype: None
        """
        self._policy = policy
        self._runtime = runtime
        self._registry = registry

    def choose(self, history: Sequence[Message], text: str) -> RouteDecision:
        """
        Choose the model for the next user message.

        :param Sequence[Message] history: The completed turns.
        :param str text: What the user says now.
        :returns: The chosen model alias and why.
        :rtype: RouteDecision
        """
        messages = (*history, Message(Role.USER, text))
        return choose_model(self._policy, messages, self._loaded())

    def _loaded(self) -> str | None:
        """
        Name the loaded model as the policy knows it.

        :returns: The alias of the first loaded model, its id when the
            registry does not know it, or None when none is loaded or the
            runtime cannot be asked.
        :rtype: str | None
        """
        try:
            running = self._runtime.running()
        except ProviderError:
            return None
        if not running:
            return None
        loaded_id = running[0].id
        for spec in self._registry.list():
            if spec.runtime_id == loaded_id:
                return spec.alias
        return loaded_id
