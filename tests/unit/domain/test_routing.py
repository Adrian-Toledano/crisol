"""Tests for the routing entities.

The file is ordered tests only.
"""

import dataclasses

import pytest

from crisol.domain.routing import (
    AUTO,
    RouteDecision,
    RoutePolicy,
    RouteRule,
)


def make_rule(**changes: object) -> RouteRule:
    """
    Build a valid rule, overriding some fields.

    :param object changes: Field values to replace.
    :returns: A rule.
    :rtype: RouteRule
    """
    fields: dict[str, object] = {
        "prompt_chars_over": 100,
        "prompt_chars_under": None,
        "code_fence": None,
        "use": "big",
    }
    fields.update(changes)
    return RouteRule(**fields)  # type: ignore[arg-type]


def test_auto_is_the_word_auto() -> None:
    """
    Check the reserved alias.

    :returns: ``None``; a pass means ``AUTO`` is ``"auto"``.
    :rtype: None
    """
    assert AUTO == "auto"


def test_rule_defaults_to_not_hard() -> None:
    """
    Check the default of ``hard``.

    :returns: ``None``; a pass means a new rule is not hard.
    :rtype: None
    """
    assert make_rule().hard is False


@pytest.mark.parametrize(
    "condition",
    [
        {"prompt_chars_over": 1},
        {"prompt_chars_under": 1},
        {"code_fence": True},
        {"code_fence": False},
        {"prompt_contains": ("exactly",)},
        {"has_tools": True},
        {"has_tools": False},
    ],
)
def test_rule_accepts_any_single_condition(
    condition: dict[str, object],
) -> None:
    """
    Check that one condition is enough, including ``code_fence=False``.

    :param dict condition: The only condition that is set.
    :returns: ``None``; a pass means the rule is built.
    :rtype: None
    """
    base: dict[str, object] = {
        "prompt_chars_over": None,
        "prompt_chars_under": None,
        "code_fence": None,
        "prompt_contains": None,
        "has_tools": None,
    }
    base.update(condition)
    assert make_rule(**base).use == "big"


@pytest.mark.parametrize(
    "phrases", [(), ("",), ("  ",), ("exactly", " ")], ids=str
)
def test_rule_rejects_an_empty_or_blank_phrase_list(
    phrases: tuple[str, ...],
) -> None:
    """
    Check that ``prompt_contains`` needs at least one real phrase.

    :param tuple phrases: An empty list, or one with a blank phrase.
    :returns: ``None``; a pass means ``ValueError`` names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="prompt_contains"):
        make_rule(prompt_chars_over=None, prompt_contains=phrases)


def test_rule_without_a_condition_is_rejected() -> None:
    """
    Check that a rule must set a condition.

    :returns: ``None``; a pass means ``ValueError`` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="condition"):
        make_rule(prompt_chars_over=None)


@pytest.mark.parametrize("field", ["prompt_chars_over", "prompt_chars_under"])
@pytest.mark.parametrize("value", [0, -5])
def test_rule_rejects_a_threshold_that_is_not_positive(
    field: str, value: int
) -> None:
    """
    Check that thresholds must be positive.

    :param str field: The threshold field.
    :param int value: A zero or negative value.
    :returns: ``None``; a pass means ``ValueError`` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        make_rule(**{field: value})


@pytest.mark.parametrize(("over", "under"), [(500, 100), (100, 100)])
def test_rule_rejects_a_range_that_can_never_match(
    over: int, under: int
) -> None:
    """
    Check that ``over`` must be below ``under`` when both are set.

    :param int over: The lower bound, not below ``under``.
    :param int under: The upper bound.
    :returns: ``None``; a pass means ``ValueError`` names both values.
    :rtype: None
    """
    with pytest.raises(ValueError, match=rf"\({over}\).*\({under}\)"):
        make_rule(prompt_chars_over=over, prompt_chars_under=under)


def test_rule_accepts_a_range_that_can_match() -> None:
    """
    Check that ``over`` below ``under`` is valid.

    :returns: ``None``; a pass means the rule is built.
    :rtype: None
    """
    rule = make_rule(prompt_chars_over=100, prompt_chars_under=500)
    assert (rule.prompt_chars_over, rule.prompt_chars_under) == (100, 500)


@pytest.mark.parametrize("use", ["", "   "])
def test_rule_rejects_a_blank_alias(use: str) -> None:
    """
    Check that ``use`` must not be blank.

    :param str use: A blank alias.
    :returns: ``None``; a pass means ``ValueError`` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="use"):
        make_rule(use=use)


def test_rule_rejects_auto_as_the_target() -> None:
    """
    Check that a rule cannot pick ``auto``.

    :returns: ``None``; a pass means ``ValueError`` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="auto"):
        make_rule(use=AUTO)


def test_policy_holds_its_values() -> None:
    """
    Check a valid policy.

    :returns: ``None``; a pass means the fields are kept as given.
    :rtype: None
    """
    rule = make_rule()
    policy = RoutePolicy(default="small", sticky=True, rules=(rule,))
    assert (policy.default, policy.sticky, policy.rules) == (
        "small",
        True,
        (rule,),
    )


def test_policy_accepts_no_rules() -> None:
    """
    Check that a policy may have no rules.

    :returns: ``None``; a pass means the policy is built.
    :rtype: None
    """
    assert RoutePolicy(default="small", sticky=False, rules=()).rules == ()


@pytest.mark.parametrize("default", ["", "  ", AUTO])
def test_policy_rejects_a_bad_default(default: str) -> None:
    """
    Check that the default is a real, non-blank alias.

    :param str default: A blank alias or ``auto``.
    :returns: ``None``; a pass means ``ValueError`` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="default"):
        RoutePolicy(default=default, sticky=True, rules=())


def test_decision_holds_its_values() -> None:
    """
    Check a decision.

    :returns: ``None``; a pass means the fields are kept as given.
    :rtype: None
    """
    decision = RouteDecision(model="big", reason="long prompt")
    assert (decision.model, decision.reason) == ("big", "long prompt")


@pytest.mark.parametrize(
    "value",
    [
        make_rule(),
        RoutePolicy(default="small", sticky=True, rules=()),
        RouteDecision(model="big", reason="r"),
    ],
)
def test_entities_are_frozen_and_slotted(value: object) -> None:
    """
    Check immutability and the absence of a ``__dict__``.

    :param object value: An entity.
    :returns: ``None``; a pass means assignment fails and no dict exists.
    :rtype: None
    """
    field = dataclasses.fields(value)[0].name  # type: ignore[arg-type]
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(value, field, None)
    assert not hasattr(value, "__dict__")


@pytest.mark.parametrize("field", ["prompt_chars_over", "prompt_chars_under"])
@pytest.mark.parametrize("value", [0, -3])
def test_a_threshold_error_names_its_field(field: str, value: int) -> None:
    """
    Check that the message names the offending threshold.

    :param str field: The threshold field set to a bad value.
    :param int value: A value that is not positive.
    :returns: ``None``; a pass means the message is exact.
    :rtype: None
    """
    with pytest.raises(ValueError, match=f"^{field} must be positive$"):
        make_rule(**{field: value})
