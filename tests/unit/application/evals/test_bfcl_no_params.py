"""Tests for BFCL functions that take no parameters.

Items are built in code. No model output is used. The file is ordered
constants, helpers, then tests.
"""

import json

import pytest

from crisol.application.evals.bfcl import ReturnedCall, check_bfcl
from crisol.domain.evals import EvalItem, ExpectedCall

NAME = "get__dot__time"
EMPTY_SCHEMA = {"type": "object", "properties": {}}
EMPTY_SCHEMA_WITH_REQUIRED = {
    "type": "object",
    "properties": {},
    "required": [],
}
# (case name, the function entry of the tool).
TOOLS: tuple[tuple[str, dict[str, object]], ...] = (
    ("empty properties", {"parameters": EMPTY_SCHEMA}),
    ("an empty required list", {"parameters": EMPTY_SCHEMA_WITH_REQUIRED}),
    ("an empty parameters object", {"parameters": {}}),
    ("no parameters key", {}),
)


def make_item(function: dict[str, object]) -> EvalItem:
    """
    Build an item whose function takes no parameters.

    :param dict[str, object] function: The function entry besides name and
        description.
    :returns: The item, accepting one call with no arguments.
    :rtype: EvalItem
    """
    tool = {
        "type": "function",
        "function": {"name": NAME, "description": "Time.", **function},
    }
    return EvalItem(
        "bf-none",
        "bfcl",
        "What time is it?",
        calls=(ExpectedCall("get.time"),),
        tools=(json.dumps(tool),),
    )


@pytest.mark.parametrize(
    ("case", "function"), TOOLS, ids=[t[0] for t in TOOLS]
)
def test_a_call_with_no_arguments_passes(
    case: str, function: dict[str, object]
) -> None:
    """
    A call with no arguments passes for a function with no parameters.

    :param str case: How the schema spells "no parameters".
    :param dict[str, object] function: The function entry.
    :returns: None; a pass means the verdict is a pass.
    :rtype: None
    """
    verdict = check_bfcl(make_item(function), (ReturnedCall(NAME),))
    assert verdict == (True, "ok"), case


@pytest.mark.parametrize(
    ("case", "function"), TOOLS, ids=[t[0] for t in TOOLS]
)
def test_an_invented_argument_fails(
    case: str, function: dict[str, object]
) -> None:
    """
    An argument given to a function with no parameters is unexpected.

    :param str case: How the schema spells "no parameters".
    :param dict[str, object] function: The function entry.
    :returns: None; a pass means the verdict names the argument.
    :rtype: None
    """
    given = ReturnedCall(NAME, (("zone", "UTC"),))
    verdict = check_bfcl(make_item(function), (given,))
    assert verdict == (False, "unexpected parameter 'zone'"), case


def test_a_wrong_name_still_fails_for_a_no_parameter_function() -> None:
    """
    The name check applies to a function with no parameters.

    :returns: None; a pass means the wrong name is reported.
    :rtype: None
    """
    item = make_item({"parameters": EMPTY_SCHEMA})
    verdict = check_bfcl(item, (ReturnedCall("get__dot__date"),))
    assert verdict == (False, "wrong function name 'get.date'")
