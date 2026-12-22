"""Choose a model for a request from the routing rules (Phase 12,
ADR-0038).

The function is pure: it reads the policy, the messages and the loaded
model, and never calls a model or a runtime.
"""

from collections.abc import Sequence

from crisol.domain.chat import Message, Role
from crisol.domain.routing import RouteDecision, RoutePolicy, RouteRule

FENCE = "`" * 3
DEFAULT_REASON = "default"


def choose_model(
    policy: RoutePolicy,
    messages: Sequence[Message],
    loaded: str | None,
) -> RouteDecision:
    """
    Choose the model for a request.

    The first rule whose conditions all hold wins. With no match the
    policy default is used.

    :param RoutePolicy policy: The routing policy.
    :param Sequence[Message] messages: The conversation so far.
    :param str | None loaded: The id of the loaded model, if any.
    :returns: The chosen model and why.
    :rtype: RouteDecision
    """
    del loaded  # read from the sticky step (commit 263)
    prompt = last_user_text(messages)
    for number, rule in enumerate(policy.rules, start=1):
        if rule_matches(rule, prompt):
            return RouteDecision(rule.use, rule_reason(number, rule))
    return RouteDecision(policy.default, DEFAULT_REASON)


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


def rule_matches(rule: RouteRule, prompt: str) -> bool:
    """
    Tell whether every condition of a rule holds for a prompt.

    :param RouteRule rule: The rule.
    :param str prompt: The latest user message.
    :returns: True when all the rule's conditions hold.
    :rtype: bool
    """
    size = len(prompt)
    over, under = rule.prompt_chars_over, rule.prompt_chars_under
    if over is not None and size <= over:
        return False
    if under is not None and size >= under:
        return False
    if rule.code_fence is None:
        return True
    return (FENCE in prompt) == rule.code_fence


def rule_reason(number: int, rule: RouteRule) -> str:
    """
    Describe a matched rule in plain words.

    :param int number: The rule's position, starting at 1.
    :param RouteRule rule: The rule.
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
    return f"rule {number}: " + " and ".join(parts)
