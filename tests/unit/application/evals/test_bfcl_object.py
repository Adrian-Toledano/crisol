"""Tests for nested-object answers in the BFCL scorer.

Items are built in code. No model output is used. The file is ordered
constants, helpers, then tests.
"""

import json
from pathlib import Path

import pytest

from crisol.application.evals.bfcl import (
    ReturnedCall,
    check_bfcl,
    load_bfcl_items,
)
from crisol.domain.evals import AnswerObject, EvalItem, ExpectedCall

TOOL = {
    "type": "function",
    "function": {
        "name": "set_options",
        "description": "Set options.",
        "parameters": {
            "type": "object",
            "properties": {"options": {"type": "object"}},
            "required": ["options"],
        },
    },
}
ACCEPTED = AnswerObject((("mode", "Fast"), ("depth", 2)))
ITEM = EvalItem(
    "bf-object",
    "bfcl",
    "Set the options.",
    calls=(ExpectedCall("set_options", (("options", (ACCEPTED,)),)),),
    tools=(json.dumps(TOOL),),
)
# (case name, the object the model gave, whether it passes).
CASES: tuple[tuple[str, dict[str, object], bool], ...] = (
    ("same keys and values", {"mode": "Fast", "depth": 2}, True),
    ("keys in another order", {"depth": 2, "mode": "Fast"}, True),
    ("a string differing by case", {"mode": "fast", "depth": 2}, True),
    ("a wrong value", {"mode": "Fast", "depth": 3}, False),
    ("a missing key", {"mode": "Fast"}, False),
    ("an extra key", {"mode": "Fast", "depth": 2, "x": 1}, False),
    ("a different key", {"mode": "Fast", "deep": 2}, False),
)


def answer(value: object) -> tuple[ReturnedCall, ...]:
    """
    Build a one-call answer with the given `options` value.

    :param object value: The value of `options`.
    :returns: A tuple holding the call.
    :rtype: tuple[ReturnedCall, ...]
    """
    return (ReturnedCall("set_options", (("options", value),)),)


@pytest.mark.parametrize(
    ("case", "given", "expected"), CASES, ids=[c[0] for c in CASES]
)
def test_an_object_is_compared_with_the_accepted_object(
    case: str, given: dict[str, object], expected: bool
) -> None:
    """
    An object passes when it has the same keys and standardized values.

    :param str case: What differs in the object.
    :param dict[str, object] given: The object the model gave.
    :param bool expected: Whether it should pass.
    :returns: None; a pass means the verdict equals `expected`.
    :rtype: None
    """
    passed, detail = check_bfcl(ITEM, answer(given))
    assert passed is expected, f"{case}: {detail}"


def test_an_object_nests_inside_an_object_and_an_array() -> None:
    """
    Objects nested in objects and in arrays are compared the same way.

    :returns: None; a pass means the nested object matches and a changed
        inner value does not.
    :rtype: None
    """
    inner = AnswerObject((("a", (AnswerObject((("b", "X"),)),)),))
    item = EvalItem(
        "bf-nested",
        "bfcl",
        "p",
        calls=(ExpectedCall("set_options", (("options", (inner,)),)),),
        tools=(json.dumps(TOOL),),
    )
    assert check_bfcl(item, answer({"a": [{"b": "x"}]}))[0] is True
    assert check_bfcl(item, answer({"a": [{"b": "y"}]}))[0] is False


def test_an_object_is_not_accepted_when_only_scalars_are() -> None:
    """
    A given object fails against a scalar accepted value.

    :returns: None; a pass means the object is not accepted.
    :rtype: None
    """
    item = EvalItem(
        "bf-scalar",
        "bfcl",
        "p",
        calls=(ExpectedCall("set_options", (("options", ("",)),)),),
        tools=(json.dumps(TOOL),),
    )
    assert check_bfcl(item, answer({"mode": "Fast"}))[0] is False


def test_an_answer_object_is_hashable_and_immutable() -> None:
    """
    An `AnswerObject` can sit in sets and cannot be changed.

    :returns: None; a pass means equal objects hash alike and a field
        assignment raises.
    :rtype: None
    """
    twin = AnswerObject((("mode", "Fast"), ("depth", 2)))
    assert hash(twin) == hash(ACCEPTED)
    with pytest.raises(AttributeError):
        ACCEPTED.pairs = ()  # type: ignore[misc]


def test_load_turns_a_stored_object_into_an_answer_object(
    tmp_path: Path,
) -> None:
    """
    A stored object in the ground truth becomes an `AnswerObject`.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the loaded item accepts the object.
    :rtype: None
    """
    line = {
        "id": "x_1",
        "prompt": "p",
        "tools": [TOOL],
        "expected": [
            {
                "name": "set_options",
                "arguments": {"options": [{"mode": "Fast", "depth": 2}]},
            }
        ],
    }
    path = tmp_path / "items.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    (item,) = load_bfcl_items(path)
    assert item.calls[0].arguments == (("options", (ACCEPTED,)),)
    assert check_bfcl(item, answer({"depth": 2, "mode": "Fast"}))[0] is True


def test_load_freezes_objects_nested_in_objects(tmp_path: Path) -> None:
    """
    An object inside an object loads hashable and scores by value.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the item hashes, the same nesting is
        correct and a wrong inner value is not.
    :rtype: None
    """
    line = {
        "id": "x_2",
        "prompt": "p",
        "tools": [TOOL],
        "expected": [
            {
                "name": "set_options",
                "arguments": {"options": [{"a": {"b": 1}}]},
            }
        ],
    }
    path = tmp_path / "items.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    (item,) = load_bfcl_items(path)
    assert isinstance(hash(item.calls[0].arguments), int)
    assert check_bfcl(item, answer({"a": {"b": 1}}))[0] is True
    assert check_bfcl(item, answer({"a": {"b": 2}}))[0] is False


def test_a_list_of_pairs_is_not_an_object() -> None:
    """
    A list shaped like an object's pairs does not match the object.

    :returns: None; a pass means a list of pairs is rejected against an
        accepted object.
    :rtype: None
    """
    item = EvalItem(
        "bf-tag",
        "bfcl",
        "p",
        calls=(
            ExpectedCall(
                "set_options",
                (("options", (AnswerObject((("a", 1),)),)),),
            ),
        ),
        tools=(json.dumps(TOOL),),
    )
    assert check_bfcl(item, answer({"a": 1}))[0] is True
    assert check_bfcl(item, answer([["a", 1]]))[0] is False


def test_a_list_imitating_the_object_form_is_not_an_object() -> None:
    """
    A list that spells out the string "object" is not an object.

    :returns: None; a pass means the list is rejected against an
        accepted object.
    :rtype: None
    """
    item = EvalItem(
        "bf-imitate",
        "bfcl",
        "p",
        calls=(
            ExpectedCall(
                "set_options",
                (("options", (AnswerObject((("a", 1),)),)),),
            ),
        ),
        tools=(json.dumps(TOOL),),
    )
    assert check_bfcl(item, answer(["object", [["a", 1]]]))[0] is False
