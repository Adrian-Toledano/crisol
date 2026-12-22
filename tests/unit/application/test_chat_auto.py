"""Tests for the per-turn model choice of `chat --model auto` (ADR-0038).

Only fakes are used. The file is ordered constants, helpers, then tests.
"""

from crisol.application.chat_auto import ChatAutoRouter
from crisol.domain.chat import Message, Role
from crisol.domain.models import ModelRole, ModelSpec, RunningModel
from crisol.domain.routing import RoutePolicy, RouteRule
from crisol.infrastructure.fakes import FakeRuntime, InMemoryRegistry

FENCE = "`" * 3
ROLES = frozenset(ModelRole)
SMALL = ModelSpec("small", "id-small", ROLES, None)
BIG = ModelSpec("big", "id-big", ROLES, None)
FENCE_RULE = RouteRule(None, None, True, "big")


def router(runtime: FakeRuntime, sticky: bool = True) -> ChatAutoRouter:
    """
    Build a router over a fence rule and the given runtime.

    :param FakeRuntime runtime: Tells which model is loaded.
    :param bool sticky: Whether the policy is sticky.
    :returns: The router.
    :rtype: ChatAutoRouter
    """
    policy = RoutePolicy("small", sticky, (FENCE_RULE,))
    return ChatAutoRouter(policy, runtime, InMemoryRegistry((SMALL, BIG)))


def loaded(model_id: str) -> RunningModel:
    """
    Make a running model.

    :param str model_id: Its runtime id.
    :returns: The running model.
    :rtype: RunningModel
    """
    return RunningModel(model_id, "ready", None)


def test_with_nothing_loaded_the_rules_decide() -> None:
    """
    No model loaded: a fenced text goes to the big model.

    :returns: Nothing. A pass means the decision names ``big``.
    :rtype: None
    """
    runtime = FakeRuntime(available=["id-small", "id-big"])
    decision = router(runtime).choose((), f"{FENCE}x{FENCE}")
    assert decision.model == "big"


def test_the_loaded_runtime_id_counts_as_its_alias_for_sticky() -> None:
    """
    The big model is loaded and a plain text would go to small: sticky
    keeps big, though the runtime reports an id and not an alias.

    :returns: Nothing. A pass means the decision names ``big``.
    :rtype: None
    """
    runtime = FakeRuntime(["id-small", "id-big"], [loaded("id-big")])
    assert router(runtime).choose((), "plain").model == "big"


def test_an_unreachable_runtime_counts_as_nothing_loaded() -> None:
    """
    The runtime cannot be asked: the choice is made as if none is loaded.

    :returns: Nothing. A pass means the plain text goes to ``small``.
    :rtype: None
    """
    runtime = FakeRuntime(["id-small"], reachable=False)
    assert router(runtime).choose((), "plain").model == "small"


def test_the_history_is_passed_with_the_new_text_last() -> None:
    """
    The new text is the latest user message, so a fence in an earlier
    turn does not decide this one.

    :returns: Nothing. A pass means the plain text goes to ``small``.
    :rtype: None
    """
    runtime = FakeRuntime(["id-small", "id-big"])
    history = (Message(Role.USER, f"{FENCE}x{FENCE}"),)
    decision = router(runtime).choose(history, "plain")
    assert decision.model == "small"


def test_an_unregistered_loaded_id_is_passed_on_as_it_is() -> None:
    """
    The runtime reports ``big``, an id the registry does not know (its
    runtime id is ``id-big``). The id is passed on unchanged, so it matches
    the policy alias and sticky keeps it for a plain text.

    :returns: Nothing. A pass means the decision names ``big``.
    :rtype: None
    """
    runtime = FakeRuntime(available=["big"], running=[loaded("big")])
    decision = router(runtime).choose((), "plain text")
    assert decision.model == "big"
