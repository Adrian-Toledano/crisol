"""Choose a model for a request from the routing rules (Phase 12,
ADR-0038).

The function is pure: it reads the policy, the messages and the loaded
model, and never calls a model or a runtime.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from crisol.domain.chat import Message, Role
from crisol.domain.routing import RouteDecision, RoutePolicy, RouteRule

FENCE = "`" * 3
DEFAULT_REASON = "default"


@dataclass(frozen=True, slots=True)
class RequestFacts:
    """
    What the rules look at in a request.

    :ivar int size: The characters in the whole request.
    :ivar str prompt: The latest user message.
    :ivar bool has_tools: Whether the request carries tool schemas.
    """

    size: int
    prompt: str
    has_tools: bool


def choose_model(
    policy: RoutePolicy,
    messages: Sequence[Message],
    loaded: str | None,
    has_tools: bool = False,
) -> RouteDecision:
    """
    Choose the model for a request.

    The size rules measure the whole request (every message); the
    code-fence and phrase rules look at the latest user message only. The
    first rule
    whose conditions all hold wins. With no match the
    policy default is used. In sticky mode a known loaded model is kept
    unless the matching rule is hard.

    :param RoutePolicy policy: The routing policy.
    :param Sequence[Message] messages: The conversation so far.
    :param str | None loaded: The id of the loaded model, if any.
    :param bool has_tools: Whether the request carries tool schemas.
    :returns: The chosen model and why.
    :rtype: RouteDecision
    """
    facts = RequestFacts(
        request_size(messages), last_user_text(messages), has_tools
    )
    prompt = facts.prompt
    for number, rule in enumerate(policy.rules, start=1):
        if rule_matches(rule, facts):
            chosen = RouteDecision(rule.use, rule_reason(number, rule, prompt))
            return apply_sticky(policy, chosen, loaded, number, rule.hard)
    default = RouteDecision(policy.default, DEFAULT_REASON)
    return apply_sticky(policy, default, loaded, None, False)


def apply_sticky(
    policy: RoutePolicy,
    chosen: RouteDecision,
    loaded: str | None,
    number: int | None,
    hard: bool,
) -> RouteDecision:
    """
    Keep the loaded model when the policy is sticky and the choice is soft.

    :param RoutePolicy policy: The routing policy.
    :param RouteDecision chosen: The decision before stickiness.
    :param str | None loaded: The id of the loaded model, if any.
    :param int | None number: The matched rule's position, or None for the
        default.
    :param bool hard: Whether the matched rule is hard.
    :returns: ``chosen``, or a decision that keeps ``loaded``.
    :rtype: RouteDecision
    """
    if not policy.sticky or hard or loaded is None:
        return chosen
    if loaded == chosen.model or loaded not in known_models(policy):
        return chosen
    source = "default" if number is None else f"rule {number}"
    reason = f"kept {loaded}: loaded, {source} is not hard"
    return RouteDecision(loaded, reason)


def known_models(policy: RoutePolicy) -> frozenset[str]:
    """
    List the models a policy can pick: its default and every rule's use.

    :param RoutePolicy policy: The routing policy.
    :returns: The model aliases.
    :rtype: frozenset[str]
    """
    return frozenset({policy.default, *(rule.use for rule in policy.rules)})


def request_size(messages: Sequence[Message]) -> int:
    """
    Count the characters of the whole request, every message included.

    :param Sequence[Message] messages: The conversation so far.
    :returns: The total number of characters.
    :rtype: int
    """
    return sum(len(message.content) for message in messages)


def last_user_text(messages: Sequence[Message]) -> str:
    """
    Return the text of the latest user message.

    :param Sequence[Message] messages: The conversation so far.
    :returns: The text, or an empty string when there is no user message.
    :rtype: str
    """
    for message in reversed(messages):
        if message.role is Role.USER:
            return message.content
    return ""


def rule_matches(rule: RouteRule, facts: RequestFacts) -> bool:
    """
    Tell whether every condition of a rule holds for a request.

    :param RouteRule rule: The rule.
    :param RequestFacts facts: The request as the rules see it.
    :returns: True when all the rule's conditions hold.
    :rtype: bool
    """
    size, prompt = facts.size, facts.prompt
    over, under = rule.prompt_chars_over, rule.prompt_chars_under
    if over is not None and size <= over:
        return False
    if under is not None and size >= under:
        return False
    if rule.code_fence is not None and (FENCE in prompt) != rule.code_fence:
        return False
    if rule.has_tools is not None and facts.has_tools != rule.has_tools:
        return False
    return rule.prompt_contains is None or bool(
        matched_phrase(rule.prompt_contains, prompt)
    )


def matched_phrase(phrases: tuple[str, ...], prompt: str) -> str | None:
    """
    Find the first listed phrase the prompt contains, ignoring case.

    :param tuple[str, ...] phrases: The phrases, in the rule's order.
    :param str prompt: The latest user message.
    :returns: The phrase as written in the rule, or None.
    :rtype: str | None
    """
    text = prompt.casefold()
    for phrase in phrases:
        if phrase.casefold() in text:
            return phrase
    return None


def rule_reason(number: int, rule: RouteRule, prompt: str) -> str:
    """
    Describe a matched rule in plain words.

    :param int number: The rule's position, starting at 1.
    :param RouteRule rule: The rule.
    :param str prompt: The latest user message, to name the phrase found.
    :returns: For example ``rule 2: code fence``.
    :rtype: str
    """
    parts: list[str] = []
    if rule.prompt_chars_over is not None:
        parts.append(f"prompt over {rule.prompt_chars_over} characters")
    if rule.prompt_chars_under is not None:
        parts.append(f"prompt under {rule.prompt_chars_under} characters")
    if rule.code_fence is not None:
        parts.append("code fence" if rule.code_fence else "no code fence")
    if rule.has_tools is not None:
        parts.append("has tools" if rule.has_tools else "no tools")
    if rule.prompt_contains is not None:
        found = matched_phrase(rule.prompt_contains, prompt)
        parts.append(f"prompt contains {found!r}")
    return f"rule {number}: " + " and ".join(parts)
