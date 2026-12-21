"""Tests for the BFCL items loader and the call checker.

Fixtures are written by hand. No model output is used. The file is ordered
constants, classes, functions, then tests.
"""

import json
from pathlib import Path

import pytest

from crisol.application.evals.bfcl import (
    ReturnedCall,
    check_bfcl,
    escape_name,
    load_bfcl_items,
    standardize_string,
    unescape_name,
)
from crisol.domain.evals import EvalItem, ExpectedCall

ITEMS_PATH = (
    Path(__file__).resolve().parents[4]
    / "config"
    / "bench"
    / "bfcl"
    / "items.jsonl"
)
EXPECTED_ITEM_COUNT = 40
PARAMS = {
    "type": "object",
    "properties": {
        "city": {"type": "string"},
        "days": {"type": "integer"},
        "ratio": {"type": "number"},
        "metric": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "free": {"description": "any type"},
    },
    "required": ["city", "days"],
}
TOOL = {
    "type": "function",
    "function": {
        "name": escape_name("weather.get"),
        "description": "d",
        "parameters": PARAMS,
    },
}
OTHER_TOOL = {
    "type": "function",
    "function": {
        "name": "other",
        "description": "d",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}
EXPECTED = ExpectedCall(
    "weather.get",
    (
        ("city", ("New York", "NYC")),
        ("days", (3,)),
        ("ratio", (0.5, "")),
        ("metric", (True, "")),
        ("tags", (("A-b", "c"),)),
        ("free", ("",)),
    ),
)
ITEM = EvalItem(
    "bfcl-1",
    "bfcl",
    "weather?",
    calls=(EXPECTED,),
    tools=(json.dumps(OTHER_TOOL), json.dumps(TOOL)),
)
DROP = object()
GOOD_ARGS: dict[str, object] = {
    "city": "new york",
    "days": 3,
    "tags": ("ab", "c"),
}


def call(**override: object) -> tuple[ReturnedCall, ...]:
    """
    Build a one-call answer from the good arguments.

    :param object override: Parameters to set or replace; the value
        `DROP` leaves a parameter out.
    :returns: A tuple holding the call.
    :rtype: tuple[ReturnedCall, ...]
    """
    merged = {**GOOD_ARGS, **override}
    args = tuple((k, v) for k, v in merged.items() if v is not DROP)
    return (ReturnedCall("weather__dot__get", args),)


def call_named(name: str) -> tuple[ReturnedCall, ...]:
    """
    Build a one-call answer with the good arguments and another name.

    :param str name: The function name.
    :returns: A tuple holding the call.
    :rtype: tuple[ReturnedCall, ...]
    """
    return (ReturnedCall(name, tuple(GOOD_ARGS.items())),)


def _ground_truth_call(item: EvalItem) -> tuple[ReturnedCall, ...]:
    """
    Build the call that uses the first accepted value of each parameter.

    :param EvalItem item: The item.
    :returns: The one call, with the escaped name.
    :rtype: tuple[ReturnedCall, ...]
    """
    expected = item.calls[0]
    args = tuple(
        (name, values[0])
        for name, values in expected.arguments
        if values and values[0] != ""
    )
    return (ReturnedCall(escape_name(expected.name), args),)


def test_escape_round_trip() -> None:
    """
    Dots become `__dot__` and come back unchanged.

    :returns: Nothing. Passes when both directions agree.
    :rtype: None
    """
    assert escape_name("math.factorial") == "math__dot__factorial"
    assert unescape_name("math__dot__factorial") == "math.factorial"
    assert unescape_name(escape_name("a.b.c")) == "a.b.c"
    assert escape_name("plain") == "plain"


def test_a_matching_call_passes() -> None:
    """
    A call with the right name and accepted values passes.

    :returns: Nothing. Passes when the verdict is True.
    :rtype: None
    """
    passed, _ = check_bfcl(ITEM, call())
    assert passed


def test_no_call_fails() -> None:
    """
    Answering with no tool call fails.

    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, ())[0]


def test_two_calls_fail() -> None:
    """
    Exactly one call is required, so two calls fail.

    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, call() + call())[0]


def test_wrong_name_fails() -> None:
    """
    A different function name fails.

    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, call_named("other"))[0]


def test_unescaped_name_also_matches() -> None:
    """
    A name that already holds the dot is accepted after unescaping.

    :returns: Nothing. Passes when the verdict is True.
    :rtype: None
    """
    assert check_bfcl(ITEM, call_named("weather.get"))[0]


def test_missing_required_parameter_fails() -> None:
    """
    Leaving out a required parameter fails and names it.

    :returns: Nothing. Passes when the verdict is False and names `days`.
    :rtype: None
    """
    passed, detail = check_bfcl(ITEM, call(days=DROP))
    assert not passed
    assert "days" in detail


def test_unexpected_parameter_fails() -> None:
    """
    A parameter that the function does not have fails.

    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, call(zip="10001"))[0]


@pytest.mark.parametrize(
    ("param", "value"),
    [
        ("days", "3"),
        ("days", 3.0),
        ("days", True),
        ("city", 5),
        ("ratio", "0.5"),
        ("metric", 1),
        ("tags", "A-b"),
        ("tags", ("ab", 1)),
    ],
)
def test_wrong_type_fails(param: str, value: object) -> None:
    """
    A value of the wrong type fails, even when it looks equal.

    :param str param: The parameter to overwrite.
    :param object value: The wrong-typed value.
    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, call(**{param: value}))[0]


def test_integer_is_accepted_for_a_number() -> None:
    """
    An int is accepted where a number is expected.

    :returns: Nothing. Passes when the int 2 matches the accepted 2.0.
    :rtype: None
    """
    expected = ExpectedCall(
        "weather.get",
        (("city", ("x",)), ("days", (3,)), ("ratio", (2.0,))),
    )
    item = EvalItem(
        "bfcl-2",
        "bfcl",
        "p",
        calls=(expected,),
        tools=(json.dumps(TOOL),),
    )
    answer = call(city="x", ratio=2, tags=DROP)
    assert check_bfcl(item, answer)[0]


def test_strings_are_compared_after_standardizing() -> None:
    """
    Case, spaces and the characters `,./-_*^` do not matter in strings.

    :returns: Nothing. Passes when the variants pass and a change of
        letters fails.
    :rtype: None
    """
    assert check_bfcl(ITEM, call(city=" N.Y-c, "))[0]
    assert not check_bfcl(ITEM, call(city="Boston"))[0]


def test_other_values_must_be_accepted() -> None:
    """
    A number outside the accepted values fails.

    :returns: Nothing. Passes when the verdict is False.
    :rtype: None
    """
    assert not check_bfcl(ITEM, call(days=4))[0]


def test_array_values_are_compared_with_standardized_strings() -> None:
    """
    Array items are standardized as strings, in order.

    :returns: Nothing. Passes when the same items pass and a different
        order fails.
    :rtype: None
    """
    assert check_bfcl(ITEM, call(tags=("A-B", "C")))[0]
    assert not check_bfcl(ITEM, call(tags=("c", "ab")))[0]


def test_a_list_from_json_counts_as_an_array() -> None:
    """
    A list value is treated like a tuple.

    :returns: Nothing. Passes when the verdict is True.
    :rtype: None
    """
    assert check_bfcl(ITEM, call(tags=["ab", "c"]))[0]


def test_omitted_optional_is_ok_only_when_empty_is_accepted() -> None:
    """
    Leaving out a parameter passes only if `""` is among its values.

    :returns: Nothing. Passes when omitting `ratio` (accepts `""`) passes
        and omitting `tags` (does not) fails.
    :rtype: None
    """
    assert check_bfcl(ITEM, call(ratio=DROP))[0]
    assert not check_bfcl(ITEM, call(tags=DROP))[0]


def test_an_empty_accepted_tuple_is_not_optional() -> None:
    """
    As in the original, a parameter with no accepted values at all is not
    optional: only `""` among the values allows leaving it out.

    :returns: Nothing. Passes when omitting it fails and giving it fails
        too, since nothing is accepted.
    :rtype: None
    """
    item = EvalItem(
        "bfcl-4",
        "bfcl",
        "p",
        calls=(
            ExpectedCall(
                "weather.get",
                (("city", ("a",)), ("days", (1,)), ("ratio", ())),
            ),
        ),
        tools=(json.dumps(TOOL),),
    )
    omitted = check_bfcl(item, call(city="a", days=1, tags=DROP))
    assert omitted[0] is False
    assert "omitted but not optional" in omitted[1]


def test_an_unconstrained_parameter_takes_any_type() -> None:
    """
    A parameter with no type in the schema is not type-checked.

    :returns: Nothing. Passes when the item with a free value passes.
    :rtype: None
    """
    item = EvalItem(
        "bfcl-3",
        "bfcl",
        "p",
        calls=(
            ExpectedCall(
                "weather.get",
                (("city", ("a",)), ("days", (1,)), ("free", (7,))),
            ),
        ),
        tools=(json.dumps(TOOL),),
    )
    answer = call(city="a", days=1, free=7, tags=DROP)
    assert check_bfcl(item, answer)[0]


def test_detail_is_one_short_line() -> None:
    """
    A failure detail has no newline and at most 200 characters.

    :returns: Nothing. Passes when the detail fits the result rule.
    :rtype: None
    """
    detail = check_bfcl(ITEM, call(city="x\n" * 300))[1]
    assert "\n" not in detail
    assert 0 < len(detail) <= 200


def test_load_reads_a_stored_item(tmp_path: Path) -> None:
    """
    A stored line becomes an `EvalItem` with escaped tool names.

    :param Path tmp_path: A temporary directory.
    :returns: Nothing. Passes when fields and escaping are right.
    :rtype: None
    """
    stored_tool = {
        "type": "function",
        "function": {
            "name": "weather.get",
            "description": "d",
            "parameters": PARAMS,
        },
    }
    line = {
        "id": "x_1",
        "prompt": "weather?",
        "tools": [stored_tool],
        "expected": [
            {"name": "weather.get", "arguments": {"tags": [["a", "b"]]}}
        ],
    }
    path = tmp_path / "items.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    (item,) = load_bfcl_items(path)
    assert (item.item_id, item.suite, item.prompt) == (
        "x_1",
        "bfcl",
        "weather?",
    )
    assert item.calls == (
        ExpectedCall("weather.get", (("tags", (("a", "b"),)),)),
    )
    sent = json.loads(item.tools[0])
    assert sent["function"]["name"] == "weather__dot__get"


def test_shipped_items_are_intact() -> None:
    """
    The shipped file has 40 unique items, each with a prompt, tools whose
    names carry no dot, and an answer that its own checker accepts.

    :returns: Nothing. Passes when every item meets those rules.
    :rtype: None
    """
    items = load_bfcl_items(ITEMS_PATH)
    assert len(items) == EXPECTED_ITEM_COUNT
    assert len({item.item_id for item in items}) == EXPECTED_ITEM_COUNT
    for item in items:
        names = [json.loads(t)["function"]["name"] for t in item.tools]
        assert all("." not in n for n in names)
        assert check_bfcl(item, _ground_truth_call(item))[0], item.item_id


def test_a_pass_says_ok() -> None:
    """
    The reason of a pass is the short word.

    :returns: Nothing. Passes when the detail is "ok".
    :rtype: None
    """
    assert check_bfcl(ITEM, call()) == (True, "ok")


@pytest.mark.parametrize(
    ("override", "detail"),
    [
        ({"city": DROP}, "missing required parameter 'city'"),
        ({"city": 5}, "wrong type for 'city': 5"),
        ({"days": "3"}, "wrong type for 'days': '3'"),
        ({"days": 4}, "value not accepted for 'days': 4"),
        ({"ratio": "x"}, "wrong type for 'ratio': 'x'"),
        ({"metric": 1}, "wrong type for 'metric': 1"),
        ({"tags": "ab"}, "wrong type for 'tags': 'ab'"),
        ({"tags": (1, 2)}, "wrong type for 'tags': (1, 2)"),
        ({"extra": 1}, "unexpected parameter 'extra'"),
        ({"tags": DROP}, "parameter 'tags' omitted but not optional"),
    ],
)
def test_each_failure_names_its_reason(
    override: dict[str, object], detail: str
) -> None:
    """
    Each way to fail gives its own reason, naming the parameter.

    :param dict[str, object] override: What to change in the good call.
    :param str detail: The expected reason.
    :returns: Nothing. Passes when the call fails with that reason.
    :rtype: None
    """
    assert check_bfcl(ITEM, call(**override)) == (False, detail)


def test_a_number_accepts_an_int_and_a_float_but_not_a_bool() -> None:
    """
    The type `number` takes ints and floats; a bool is neither.

    :returns: Nothing. Passes for 1 vs 0.5 vs True on `ratio`.
    :rtype: None
    """
    item = EvalItem(
        "bfcl-5",
        "bfcl",
        "p",
        calls=(
            ExpectedCall(
                "weather.get",
                (("city", ("a",)), ("days", (1,)), ("ratio", (0.5, 1))),
            ),
        ),
        tools=(json.dumps(TOOL),),
    )
    base = {"city": "a", "days": 1, "tags": DROP}
    assert check_bfcl(item, call(**base, ratio=0.5))[0]
    assert check_bfcl(item, call(**base, ratio=1))[0]
    assert check_bfcl(item, call(**base, ratio=True))[0] is False


def test_an_array_without_item_types_takes_any_elements() -> None:
    """
    An array schema with no `items` checks only that it is a list.

    :returns: Nothing. Passes when mixed elements pass and a scalar fails.
    :rtype: None
    """
    schema = {
        "type": "object",
        "properties": {"raw": {"type": "array"}},
        "required": ["raw"],
    }
    tool = {
        "type": "function",
        "function": {"name": "f", "description": "d", "parameters": schema},
    }
    item = EvalItem(
        "bfcl-6",
        "bfcl",
        "p",
        calls=(ExpectedCall("f", (("raw", ((1, "a"),)),)),),
        tools=(json.dumps(tool),),
    )
    good = (ReturnedCall("f", (("raw", (1, "a")),)),)
    scalar = (ReturnedCall("f", (("raw", 1),)),)
    assert check_bfcl(item, good) == (True, "ok")
    assert check_bfcl(item, scalar)[0] is False


def test_a_function_with_no_schema_rejects_every_argument() -> None:
    """
    When the item offers no tool of that name, any parameter is
    unexpected and a call with none is judged on the accepted values.

    :returns: Nothing. Passes when a given parameter is named as
        unexpected.
    :rtype: None
    """
    item = EvalItem(
        "bfcl-7",
        "bfcl",
        "p",
        calls=(ExpectedCall("weather.get", (("city", ("a",)),)),),
        tools=(json.dumps(OTHER_TOOL),),
    )
    verdict = check_bfcl(item, call(city="a"))
    assert verdict == (False, "unexpected parameter 'city'")


def test_a_parameter_the_item_does_not_accept_is_unexpected() -> None:
    """
    A parameter that is in the schema but has no accepted values in the
    item is unexpected, not a crash.

    :returns: Nothing. Passes when the reason names `ratio`.
    :rtype: None
    """
    item = EvalItem(
        "bfcl-8",
        "bfcl",
        "p",
        calls=(
            ExpectedCall("weather.get", (("city", ("a",)), ("days", (1,)))),
        ),
        tools=(json.dumps(TOOL),),
    )
    verdict = check_bfcl(item, call(city="a", days=1, ratio=0.5, tags=DROP))
    assert verdict == (False, "unexpected parameter 'ratio'")


def test_a_schema_without_required_has_no_required_parameters() -> None:
    """
    A function whose schema lists no `required` can be called with none.

    :returns: Nothing. Passes when the empty call passes.
    :rtype: None
    """
    tool = {
        "type": "function",
        "function": {
            "name": "f",
            "description": "d",
            "parameters": {"type": "object"},
        },
    }
    item = EvalItem(
        "bfcl-9",
        "bfcl",
        "p",
        calls=(ExpectedCall("f", ()),),
        tools=(json.dumps(tool),),
    )
    assert check_bfcl(item, (ReturnedCall("f"),)) == (True, "ok")


def test_standardize_string_drops_marks_lowercases_and_swaps_quotes() -> None:
    """
    The comparison form of a string.

    :returns: Nothing. Passes when each rule shows in the result.
    :rtype: None
    """
    assert standardize_string("A b,C.d/E-f_G*h^I") == "abcdefghi"
    assert standardize_string("It's") == 'it"s'


def _two_accepted_calls_item() -> EvalItem:
    """
    Build an item that accepts two calls of the same function.

    :returns: The item, whose first call wants days 1 and second days 2.
    :rtype: EvalItem
    """
    calls = tuple(
        ExpectedCall("weather.get", (("city", ("a",)), ("days", (days,))))
        for days in (1, 2)
    )
    return EvalItem(
        "bfcl-10", "bfcl", "p", calls=calls, tools=(json.dumps(TOOL),)
    )


def test_a_call_matching_the_second_accepted_call_passes() -> None:
    """
    When two accepted calls share a name, matching the second is enough.

    :returns: Nothing. Passes when days 2 passes and days 3 fails with the
        reason of the first accepted call.
    :rtype: None
    """
    item = _two_accepted_calls_item()
    base = {"city": "a", "tags": DROP}
    assert check_bfcl(item, call(**base, days=2)) == (True, "ok")
    assert check_bfcl(item, call(**base, days=3)) == (
        False,
        "value not accepted for 'days': 3",
    )
