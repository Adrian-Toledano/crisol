"""Pick the model of one eval item for `crisol bench eval -m auto`
(Phase 12, ADR-0038).

It wraps the pure `choose_model` so the eval runner can ask, item by item,
which model should answer, with the model that answered the previous item
as the loaded one. Nothing here calls a model or a runtime.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.application.model_router import choose_model
from crisol.domain.chat import Message, Role
from crisol.domain.evals import EvalItem
from crisol.domain.routing import RoutePolicy


@dataclass(frozen=True, slots=True)
class Choice:
    """
    The model chosen for one item.

    :ivar str alias: The registry alias the rules picked.
    :ivar str runtime_id: The id sent to the server.
    """

    alias: str
    runtime_id: str


class EvalAutoRouter:
    """
    Chooses the model of each eval item from a routing policy.
    """

    def __init__(
        self, policy: RoutePolicy, resolve: Callable[[str], str]
    ) -> None:
        """
        Build the router.

        :param RoutePolicy policy: The routing policy.
        :param Callable[[str], str] resolve: Turns an alias into the
            runtime id.
        :returns: Nothing.
        :rtype: None
        """
        self._policy = policy
        self._resolve = resolve

    def choose(self, item: EvalItem, loaded: str | None) -> Choice:
        """
        Choose the model for one item.

        :param EvalItem item: The item; its prompt and tools are the
            request.
        :param str | None loaded: The alias that served the previous
            item, or None for the first.
        :returns: The alias and the runtime id.
        :rtype: Choice
        """
        messages = (Message(Role.USER, item.prompt),)
        decision = choose_model(
            self._policy, messages, loaded, has_tools=bool(item.tools)
        )
        return Choice(decision.model, self._resolve(decision.model))
