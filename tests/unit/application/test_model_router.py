"""Tests for choosing a model from routing rules (Phase 12, ADR-0038).

The file is ordered constants, helpers, then tests.
"""

from crisol.application.model_router import choose_model, last_user_text
from crisol.domain.chat import Message, Role
from crisol.domain.routing import RoutePolicy, RouteRule

FENCE = "`" * 3
CODER_RULE = RouteRule(None, None, True, "coder")
HARD_RULE = RouteRule(None, None, True, "coder", hard=True)


def policy(*rules: RouteRule) -> RoutePolicy:
    """
    Build a non-sticky policy with the default ``base``.

    :param RouteRule rules: The rules, in order.
    :returns: The policy.
    :rtype: RoutePolicy
    """
    return RoutePolicy("base", False, rules)


def sticky(*rules: RouteRule) -> RoutePolicy:
    """
    Build a sticky policy with the default ``base``.

    :param RouteRule rules: The rules, in order.
    :returns: The policy.
    :rtype: RoutePolicy
    """
    return RoutePolicy("base", True, rules)


def user(text: str) -> tuple[Message, ...]:
    """
    Build a conversation whose last message is from the user.

    :param str text: The text of that message.
    :returns: The messages.
    :rtype: tuple[Message, ...]
    """
    return (Message(Role.USER, text),)


def test_no_match_gives_the_default() -> None:
    """
    With no matching rule the default model is chosen.

    :returns: Nothing. Passes when the default and its reason come back.
    :rtype: None
    """
    rule = RouteRule(None, None, True, "coder")
    decision = choose_model(policy(rule), user("hi"), None)
    assert (decision.model, decision.reason) == ("base", "default")


def test_no_rules_gives_the_default() -> None:
    """
    An empty rule list chooses the default.

    :returns: Nothing. Passes when the default comes back.
    :rtype: None
    """
    assert choose_model(policy(), user("hi"), None).model == "base"


def test_code_fence_rule_matches() -> None:
    """
    A message with a triple backtick matches a code-fence rule.

    :returns: Nothing. Passes when the rule's model and reason come back.
    :rtype: None
    """
    rules = (
        RouteRule(100, None, None, "big"),
        RouteRule(None, None, True, "coder"),
    )
    decision = choose_model(policy(*rules), user(f"x {FENCE} y"), None)
    assert (decision.model, decision.reason) == ("coder", "rule 2: code fence")


def test_code_fence_false_matches_a_plain_message() -> None:
    """
    A rule with ``code_fence=False`` matches a message without a fence.

    :returns: Nothing. Passes when the rule's model comes back.
    :rtype: None
    """
    rule = RouteRule(None, None, False, "plain")
    decision = choose_model(policy(rule), user("hi"), None)
    assert decision.model == "plain"
    assert decision.reason == "rule 1: no code fence"


def test_long_prompt_matches_over() -> None:
    """
    A prompt with more characters than the threshold matches.

    :returns: Nothing. Passes when the rule's model and reason come back.
    :rtype: None
    """
    rule = RouteRule(10, None, None, "big")
    decision = choose_model(policy(rule), user("x" * 11), None)
    assert decision.model == "big"
    assert decision.reason == "rule 1: prompt over 10 characters"


def test_prompt_equal_to_over_does_not_match() -> None:
    """
    The over threshold is strict.

    :returns: Nothing. Passes when the default is chosen.
    :rtype: None
    """
    rule = RouteRule(10, None, None, "big")
    assert choose_model(policy(rule), user("x" * 10), None).model == "base"


def test_short_prompt_matches_under() -> None:
    """
    A prompt with fewer characters than the threshold matches.

    :returns: Nothing. Passes when the rule's model and reason come back.
    :rtype: None
    """
    rule = RouteRule(None, 10, None, "small")
    decision = choose_model(policy(rule), user("x" * 9), None)
    assert decision.model == "small"
    assert decision.reason == "rule 1: prompt under 10 characters"


def test_prompt_equal_to_under_does_not_match() -> None:
    """
    The under threshold is strict.

    :returns: Nothing. Passes when the default is chosen.
    :rtype: None
    """
    rule = RouteRule(None, 10, None, "small")
    assert choose_model(policy(rule), user("x" * 10), None).model == "base"


def test_all_conditions_of_a_rule_are_needed() -> None:
    """
    A rule with two conditions does not match when only one holds.

    :returns: Nothing. Passes when the default is chosen, then the rule
        when both hold.
    :rtype: None
    """
    rule = RouteRule(10, None, True, "both")
    only_long = choose_model(policy(rule), user("x" * 20), None)
    both = choose_model(policy(rule), user("x" * 20 + FENCE), None)
    assert only_long.model == "base"
    assert both.model == "both"
    assert both.reason == ("rule 1: prompt over 10 characters and code fence")


def test_first_matching_rule_wins() -> None:
    """
    When two rules match, the earlier one is used.

    :returns: Nothing. Passes when the first rule's model comes back.
    :rtype: None
    """
    rules = (
        RouteRule(None, None, True, "first"),
        RouteRule(None, None, True, "second"),
    )
    decision = choose_model(policy(*rules), user(FENCE), None)
    assert decision.model == "first"


def test_fence_reads_only_the_last_user_message() -> None:
    """
    The fence is read from the latest user message, not earlier ones or
    the assistant's.

    :returns: Nothing. Passes when the default is chosen.
    :rtype: None
    """
    messages = (
        Message(Role.USER, FENCE + "x" * 50),
        Message(Role.ASSISTANT, FENCE),
        Message(Role.USER, "hi"),
        Message(Role.ASSISTANT, FENCE + "y" * 50),
    )
    assert choose_model(policy(CODER_RULE), messages, None).model == "base"


def test_no_user_message_counts_as_empty() -> None:
    """
    Without a user message the prompt is empty and has no fence.

    :returns: Nothing. Passes when an under rule matches.
    :rtype: None
    """
    rule = RouteRule(None, 5, False, "small")
    assert choose_model(policy(rule), (), None).model == "small"


def test_sticky_keeps_the_loaded_model_for_a_soft_rule() -> None:
    """
    A soft rule does not displace a different known loaded model.

    :returns: Nothing. Passes when the loaded model and the reason come
        back.
    :rtype: None
    """
    decision = choose_model(sticky(CODER_RULE), user(FENCE), "base")
    assert decision.model == "base"
    assert decision.reason == "kept base: loaded, rule 1 is not hard"


def test_sticky_switches_for_a_hard_rule() -> None:
    """
    A hard rule overrides the loaded model.

    :returns: Nothing. Passes when the rule's model comes back.
    :rtype: None
    """
    decision = choose_model(sticky(HARD_RULE), user(FENCE), "base")
    assert (decision.model, decision.reason) == ("coder", "rule 1: code fence")


def test_sticky_keeps_when_default_differs_from_loaded() -> None:
    """
    With no rule match, the default yields to a loaded known model.

    :returns: Nothing. Passes when the loaded model is kept.
    :rtype: None
    """
    policy_ = sticky(CODER_RULE)
    decision = choose_model(policy_, user("hi"), "coder")
    assert decision.model == "coder"
    assert decision.reason == "kept coder: loaded, default is not hard"


def test_sticky_with_the_same_model_changes_nothing() -> None:
    """
    When the choice equals the loaded model the plain reason stays.

    :returns: Nothing. Passes when the rule's reason comes back.
    :rtype: None
    """
    decision = choose_model(sticky(CODER_RULE), user(FENCE), "coder")
    assert (decision.model, decision.reason) == ("coder", "rule 1: code fence")


def test_sticky_switches_when_nothing_is_loaded() -> None:
    """
    Without a loaded model the rule is followed.

    :returns: Nothing. Passes when the rule's model comes back.
    :rtype: None
    """
    decision = choose_model(sticky(CODER_RULE), user(FENCE), None)
    assert decision.model == "coder"


def test_sticky_switches_when_the_loaded_model_is_unknown() -> None:
    """
    A loaded model outside the policy is not kept.

    :returns: Nothing. Passes when the rule's model comes back.
    :rtype: None
    """
    decision = choose_model(sticky(CODER_RULE), user(FENCE), "other")
    assert decision.model == "coder"


def test_not_sticky_ignores_the_loaded_model() -> None:
    """
    With ``sticky`` False the loaded model plays no part.

    :returns: Nothing. Passes when the rule's model comes back.
    :rtype: None
    """
    decision = choose_model(policy(CODER_RULE), user(FENCE), "base")
    assert decision.model == "coder"


def test_known_models_include_every_rule_use() -> None:
    """
    A model used only by a later rule counts as known.

    :returns: Nothing. Passes when it is kept over an earlier rule.
    :rtype: None
    """
    rules = (CODER_RULE, RouteRule(5, None, None, "big"))
    decision = choose_model(sticky(*rules), user("x"), "big")
    assert decision.model == "big"


def test_size_rule_counts_the_whole_history() -> None:
    """
    Many short messages whose total passes ``over`` match the rule.

    :returns: Nothing. Passes when the big model is chosen.
    :rtype: None
    """
    rule = RouteRule(10, None, None, "big")
    history = (
        Message(Role.USER, "xxxx"),
        Message(Role.ASSISTANT, "xxxx"),
        Message(Role.USER, "xxxx"),
    )
    assert choose_model(policy(rule), history, None).model == "big"


def test_under_rule_does_not_match_a_long_history() -> None:
    """
    A short last message does not match ``under`` when the total is long.

    :returns: Nothing. Passes when the default is chosen.
    :rtype: None
    """
    rule = RouteRule(None, 10, None, "small")
    history = (Message(Role.USER, "x" * 20), Message(Role.USER, "hi"))
    assert choose_model(policy(rule), history, None).model == "base"


def test_code_fence_checks_only_the_last_user_message() -> None:
    """
    A fence in an earlier message does not match a code-fence rule.

    :returns: Nothing. Passes when the default is chosen.
    :rtype: None
    """
    history = (
        Message(Role.USER, f"x {FENCE} y"),
        Message(Role.USER, "plain"),
    )
    assert choose_model(policy(CODER_RULE), history, None).model == "base"


def test_last_user_text_is_empty_without_a_user_message() -> None:
    """
    With no user message the latest user text is an empty string.

    :returns: Nothing. Passes when the text is empty.
    :rtype: None
    """
    assert last_user_text((Message(Role.ASSISTANT, "hello"),)) == ""
