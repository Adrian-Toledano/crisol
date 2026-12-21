"""
BFCL scoring on messy but realistic tool output.

The scorer reads the structured `tool_calls` of the reply, as the
llama.cpp server parses them (native tools, `--jinja`). It does not parse
calls written in the reply text. Each case is a hand-written reply; the
rule that decides it is in the case name. See
docs/research/phase-7b-checks.md.
"""

import json

import pytest

from crisol.application.evals.runner import NO_CALL_HINT, score_bfcl
from crisol.domain.chat import ChatResult, Message, Role, ToolCall
from crisol.domain.evals import AnswerValue, EvalItem, ExpectedCall

TOOL = {
    "type": "function",
    "function": {
        "name": "book__dot__table",
        "description": "Book a table.",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string"},
                "guests": {"type": "integer"},
                "budget": {"type": "number"},
                "vegan": {"type": "boolean"},
                "options": {"type": "object"},
            },
            "required": ["city", "guests"],
        },
    },
}
ACCEPTED: tuple[tuple[str, tuple[AnswerValue, ...]], ...] = (
    ("city", ("Paris", "paris")),
    ("guests", (4,)),
    ("budget", (50.5, "")),
    ("vegan", (True, "")),
    ("options", ("",)),
)
ITEM = EvalItem(
    "bf-messy",
    "bfcl",
    "Book a table.",
    calls=(ExpectedCall("book.table", ACCEPTED),),
    tools=(json.dumps(TOOL),),
)
NAME = "book__dot__table"
RIGHT = '{"city": "Paris", "guests": 4}'

# (case name, tool calls as (name, raw arguments), reply text, passes).
CASES: tuple[tuple[str, tuple[tuple[str, str], ...], str, bool], ...] = (
    ("clean call", ((NAME, RIGHT),), "", True),
    (
        "prose around a structured call",
        ((NAME, RIGHT),),
        "Sure! Booking.",
        True,
    ),
    (
        "argument order does not matter",
        ((NAME, '{"guests": 4, "city": "Paris"}'),),
        "",
        True,
    ),
    (
        "optional given and accepted",
        ((NAME, '{"city": "Paris", "guests": 4, "budget": 50.5}'),),
        "",
        True,
    ),
    ("optional omitted", ((NAME, RIGHT),), "", True),
    (
        "an integer where a number is expected",
        ((NAME, '{"city": "Paris", "guests": 4, "budget": 50}'),),
        "",
        False,
    ),
    (
        "wrong optional value",
        ((NAME, '{"city": "Paris", "guests": 4, "budget": 60.0}'),),
        "",
        False,
    ),
    (
        "an integer written as a string",
        ((NAME, '{"city": "Paris", "guests": "4"}'),),
        "",
        False,
    ),
    (
        "a float for an integer",
        ((NAME, '{"city": "Paris", "guests": 4.0}'),),
        "",
        False,
    ),
    (
        "a number written as a string",
        ((NAME, '{"city": "Paris", "guests": 4, "budget": "50.5"}'),),
        "",
        False,
    ),
    (
        "a boolean written as a string",
        ((NAME, '{"city": "Paris", "guests": 4, "vegan": "true"}'),),
        "",
        False,
    ),
    (
        "a boolean for an integer",
        ((NAME, '{"city": "Paris", "guests": true}'),),
        "",
        False,
    ),
    (
        "null for a required string",
        ((NAME, '{"city": null, "guests": 4}'),),
        "",
        False,
    ),
    ("a missing required argument", ((NAME, '{"city": "Paris"}'),), "", False),
    (
        "an invented argument",
        ((NAME, '{"city": "Paris", "guests": 4, "tip": 1}'),),
        "",
        False,
    ),
    (
        "a string differing by case and punctuation",
        ((NAME, '{"city": " PARIS. ", "guests": 4}'),),
        "",
        True,
    ),
    (
        "a nested object, which no item can accept",
        (
            (
                NAME,
                '{"city": "Paris", "guests": 4, "options": {"window": false}}',
            ),
        ),
        "",
        False,
    ),
    ("the same call twice", ((NAME, RIGHT), (NAME, RIGHT)), "", False),
    ("two different calls", ((NAME, RIGHT), ("other", "{}")), "", False),
    ("the unescaped name", (("book.table", RIGHT),), "", True),
    (
        "a trailing comma in the arguments",
        ((NAME, '{"city": "Paris", "guests": 4,}'),),
        "",
        False,
    ),
    (
        "arguments inside a code fence",
        ((NAME, "```json\n" + RIGHT + "\n```"),),
        "",
        False,
    ),
    (
        "arguments with prose before them",
        ((NAME, "Here: " + RIGHT),),
        "",
        False,
    ),
    (
        "arguments as a JSON string of JSON",
        ((NAME, json.dumps(RIGHT)),),
        "",
        False,
    ),
    (
        "a duplicated key keeps the last",
        ((NAME, '{"city": "Rome", "city": "Paris", "guests": 4}'),),
        "",
        True,
    ),
    ("an empty arguments text", ((NAME, ""),), "", False),
    (
        "no call and a call in a fenced reply",
        (),
        '```json\n{"name": "book.table"}\n```',
        False,
    ),
    ("no call and no text", (), "", False),
)


def make_reply(calls: tuple[tuple[str, str], ...], text: str) -> ChatResult:
    """
    Build a reply with the given tool calls and text.

    :param tuple[tuple[str, str], ...] calls: (name, raw arguments) pairs.
    :param str text: The reply text.
    :returns: The reply.
    :rtype: ChatResult
    """
    return ChatResult(
        message=Message(Role.ASSISTANT, text),
        model="m1",
        usage=None,
        timings=None,
        finish_reason="stop",
        tool_calls=tuple(ToolCall(n, a) for n, a in calls),
    )


@pytest.mark.parametrize(
    ("case", "calls", "text", "expected"), CASES, ids=[c[0] for c in CASES]
)
def test_messy_tool_output_is_scored_by_the_bfcl_rule(
    case: str,
    calls: tuple[tuple[str, str], ...],
    text: str,
    expected: bool,
) -> None:
    """
    Each messy reply passes or fails as the BFCL rule says.

    :param str case: What is messy about the reply.
    :param tuple[tuple[str, str], ...] calls: (name, raw arguments) pairs.
    :param str text: The reply text.
    :param bool expected: Whether the reply should pass.
    :returns: None; a pass means the score equals `expected` and the reason
        is one line.
    :rtype: None
    """
    passed, detail = score_bfcl(ITEM, make_reply(calls, text))
    assert passed is expected, f"{case}: {detail}"
    assert "\n" not in detail


@pytest.mark.parametrize("arguments", ["", "  \n", "{}"])
def test_empty_arguments_are_no_arguments(arguments: str) -> None:
    """
    An empty or blank arguments text scores as `{}` for a function with no
    parameters, as servers send it for a call without arguments.

    :param str arguments: The raw arguments text.
    :returns: None; a pass means the call passes.
    :rtype: None
    """
    tool = {
        "type": "function",
        "function": {
            "name": "ping",
            "description": "Ping.",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    item = EvalItem(
        "bf-none",
        "bfcl",
        "Ping.",
        calls=(ExpectedCall("ping", ()),),
        tools=(json.dumps(tool),),
    )
    passed, detail = score_bfcl(item, make_reply((("ping", arguments),), ""))
    assert passed, detail


def test_empty_arguments_miss_a_required_parameter() -> None:
    """
    An empty arguments text for a function that needs parameters fails as a
    missing required parameter, not as invalid JSON.

    :returns: None; a pass means the reason is not "not JSON".
    :rtype: None
    """
    passed, detail = score_bfcl(ITEM, make_reply(((NAME, ""),), ""))
    assert passed is False
    assert "not JSON" not in detail


def test_a_call_written_in_the_text_is_not_parsed() -> None:
    """
    A reply with text and no structured call says the server may lack
    `--jinja`, even when the text holds a correct call.

    :returns: None; a pass means the hint is the reason.
    :rtype: None
    """
    text = 'book.table(city="Paris", guests=4)'
    passed, detail = score_bfcl(ITEM, make_reply((), text))
    assert (passed, detail) == (False, NO_CALL_HINT)
