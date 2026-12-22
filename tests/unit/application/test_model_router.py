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


def words(*phrases: str, use: str = "big") -> RouteRule:
    """
    Build a rule that matches when the prompt contains a phrase.

    :param str phrases: The phrases, any of which matches.
    :param str use: The model the rule picks.
    :returns: The rule.
    :rtype: RouteRule
    """
    return RouteRule(None, None, None, use, prompt_contains=tuple(phrases))


def test_prompt_contains_matches_a_phrase_and_names_it() -> None:
    """
    A listed phrase in the last user message matches the rule.

    :returns: ``None``; a pass means the model and the matched phrase are
        in the decision.
    :rtype: None
    """
    rule = words("at least", "exactly")
    decision = choose_model(policy(rule), user("Use exactly 3 words"), None)
    assert decision.model == "big"
    assert decision.reason == "rule 1: prompt contains 'exactly'"


def test_prompt_contains_ignores_case() -> None:
    """
    The phrase and the prompt are compared without case.

    :returns: ``None``; a pass means an upper-case prompt matches.
    :rtype: None
    """
    decision = choose_model(
        policy(words("Format As")), user("FORMAT AS x"), None
    )
    assert decision.model == "big"


def test_prompt_contains_is_a_plain_substring() -> None:
    """
    The match is a substring, with no word boundary and no pattern.

    :returns: ``None``; a pass means a phrase inside a word matches and a
        dot is not a wildcard.
    :rtype: None
    """
    assert (
        choose_model(policy(words("act")), user("exactly"), None).model
        == "big"
    )
    assert (
        choose_model(policy(words("a.t")), user("act"), None).model == "base"
    )


def test_prompt_contains_without_a_listed_phrase_does_not_match() -> None:
    """
    A prompt with none of the phrases falls through to the default.

    :returns: ``None``; a pass means the default is chosen.
    :rtype: None
    """
    decision = choose_model(policy(words("exactly")), user("hello"), None)
    assert decision.model == "base"


def test_prompt_contains_reads_only_the_last_user_message() -> None:
    """
    An earlier user message and an assistant reply do not count.

    :returns: ``None``; a pass means the default is chosen.
    :rtype: None
    """
    messages = (
        Message(Role.USER, "exactly"),
        Message(Role.ASSISTANT, "exactly"),
        Message(Role.USER, "hello"),
    )
    assert (
        choose_model(policy(words("exactly")), messages, None).model == "base"
    )


def test_prompt_contains_needs_every_other_condition() -> None:
    """
    The phrase list is one condition; the others must hold too.

    :returns: ``None``; a pass means a phrase with a failing size
        condition does not match.
    :rtype: None
    """
    rule = RouteRule(100, None, None, "big", prompt_contains=("exactly",))
    assert choose_model(policy(rule), user("exactly"), None).model == "base"


def test_first_matching_rule_wins_with_phrases() -> None:
    """
    An earlier rule that matches beats a later phrase rule.

    :returns: ``None``; a pass means rule 1 is chosen.
    :rtype: None
    """
    rules = (RouteRule(None, None, False, "plain"), words("exactly"))
    decision = choose_model(policy(*rules), user("exactly"), None)
    assert decision.model == "plain"


def test_a_phrase_rule_can_be_hard_in_sticky_mode() -> None:
    """
    A hard phrase rule overrides the loaded model; a soft one does not.

    :returns: ``None``; a pass means hard switches and soft keeps.
    :rtype: None
    """
    hard = RouteRule(None, None, None, "big", True, ("exactly",))
    soft = words("exactly")
    assert choose_model(sticky(hard), user("exactly"), "base").model == "big"
    assert choose_model(sticky(soft), user("exactly"), "base").model == "base"


def tools_rule(wanted: bool, use: str = "big") -> RouteRule:
    """
    Build a rule that matches on whether the request carries tools.

    :param bool wanted: True to match a request with tools, False to match
        one without.
    :param str use: The model the rule picks.
    :returns: The rule.
    :rtype: RouteRule
    """
    return RouteRule(None, None, None, use, has_tools=wanted)


def test_has_tools_true_matches_a_request_with_tools() -> None:
    """
    A request that carries tools matches ``has_tools: true``.

    :returns: ``None``; a pass means the model and the reason come back.
    :rtype: None
    """
    decision = choose_model(
        policy(tools_rule(True)), user("hi"), None, has_tools=True
    )
    assert (decision.model, decision.reason) == ("big", "rule 1: has tools")


def test_has_tools_true_does_not_match_a_request_without_tools() -> None:
    """
    A request with no tools falls through a ``has_tools: true`` rule.

    :returns: ``None``; a pass means the default is chosen, also when the
        argument is left out.
    :rtype: None
    """
    rules = policy(tools_rule(True))
    assert choose_model(rules, user("hi"), None).model == "base"
    assert choose_model(rules, user("hi"), None, has_tools=False).model == (
        "base"
    )


def test_has_tools_false_matches_a_request_without_tools() -> None:
    """
    ``has_tools: false`` matches a request with no tools only.

    :returns: ``None``; a pass means it matches without tools, not with.
    :rtype: None
    """
    rules = policy(tools_rule(False, "plain"))
    without = choose_model(rules, user("hi"), None)
    assert (without.model, without.reason) == ("plain", "rule 1: no tools")
    with_tools = choose_model(rules, user("hi"), None, has_tools=True)
    assert with_tools.model == "base"


def test_has_tools_combines_with_phrases_in_one_rule() -> None:
    """
    Every condition of a rule must hold, tools and phrases alike.

    :returns: ``None``; a pass means only tools plus a phrase match, and
        the reason names both.
    :rtype: None
    """
    rule = RouteRule(
        None, None, None, "big", has_tools=True, prompt_contains=("call",)
    )
    rules = policy(rule)
    assert choose_model(rules, user("call it"), None).model == "base"
    assert choose_model(rules, user("hi"), None, has_tools=True).model == (
        "base"
    )
    both = choose_model(rules, user("call it"), None, has_tools=True)
    assert both.reason == "rule 1: has tools and prompt contains 'call'"


def test_a_tools_rule_can_be_hard_in_sticky_mode() -> None:
    """
    A hard tools rule overrides the loaded model; a soft one does not.

    :returns: ``None``; a pass means hard switches and soft keeps.
    :rtype: None
    """
    hard = RouteRule(None, None, None, "big", True, None, True)
    soft = tools_rule(True)
    chosen = choose_model(sticky(hard), user("hi"), "base", has_tools=True)
    kept = choose_model(sticky(soft), user("hi"), "base", has_tools=True)
    assert (chosen.model, kept.model) == ("big", "base")
