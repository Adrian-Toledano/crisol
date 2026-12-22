"""Tests for the eval entities.

The file is ordered constants, helpers, then tests.
"""

import re
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from crisol.domain.evals import (
    EVAL_SUITES,
    RUN_MODES,
    EvalItem,
    EvalResult,
    ExpectedCall,
    ExpectedInstruction,
    one_line,
)

NOW = datetime(2026, 12, 19, tzinfo=UTC)
LOWER = ExpectedInstruction("change_case:english_lowercase")
CALL = ExpectedCall("get_weather", (("city", ("Paris", "paris")),))


def ifeval_item(**changes: object) -> EvalItem:
    """
    Build a valid IFEval item, with some fields replaced.

    :param object changes: Fields to override.
    :returns: The item.
    :rtype: EvalItem
    """
    fields: dict[str, object] = {
        "item_id": "ifeval-1",
        "suite": "ifeval",
        "prompt": "Write a poem.",
        "instructions": (LOWER,),
    }
    return EvalItem(**{**fields, **changes})  # type: ignore[arg-type]


def result(**changes: object) -> EvalResult:
    """
    Build a valid result, with some fields replaced.

    :param object changes: Fields to override.
    :returns: The result.
    :rtype: EvalResult
    """
    fields: dict[str, object] = {
        "item_id": "gsm8k-1",
        "suite": "gsm8k",
        "passed": True,
        "detail": "18 == 18",
        "model": "qwen3-1.7b-q8_0",
        "at": NOW,
    }
    return EvalResult(**{**fields, **changes})  # type: ignore[arg-type]


def test_suites_are_the_three_public_sets() -> None:
    """
    The known suite names are ifeval, gsm8k and bfcl.

    :returns: Nothing. Passes when the tuple holds exactly those names.
    :rtype: None
    """
    assert EVAL_SUITES == ("ifeval", "gsm8k", "bfcl")


def test_run_modes_are_the_three_stored_spellings() -> None:
    """
    The run modes keep the text `eval.csv` stores them as.

    :returns: Nothing. Passes when the tuple holds exactly quick, full and
        quick-stopped, in that order.
    :rtype: None
    """
    assert RUN_MODES == ("quick", "full", "quick-stopped")


def test_ifeval_item_keeps_its_fields() -> None:
    """
    An IFEval item stores its id, suite, prompt and instructions.

    :returns: Nothing. Passes when the fields are kept and the other
        answer fields are empty.
    :rtype: None
    """
    item = ifeval_item()
    assert (item.item_id, item.suite, item.prompt) == (
        "ifeval-1",
        "ifeval",
        "Write a poem.",
    )
    assert item.instructions == (LOWER,)
    assert item.final_number is None
    assert item.calls == ()
    assert item.tools == ()


def test_instruction_kwargs_default_to_empty() -> None:
    """
    An instruction without arguments has an empty kwargs tuple.

    :returns: Nothing. Passes when kwargs is ().
    :rtype: None
    """
    assert LOWER.kwargs == ()


def test_gsm8k_item_keeps_the_final_number() -> None:
    """
    A GSM8K item stores the expected final number.

    :returns: Nothing. Passes when final_number is kept.
    :rtype: None
    """
    item = EvalItem("gsm8k-1", "gsm8k", "2+2?", final_number=4)
    assert item.final_number == 4


def test_gsm8k_item_accepts_zero_as_the_answer() -> None:
    """
    Zero is a valid final number, not a missing one.

    :returns: Nothing. Passes when no error is raised.
    :rtype: None
    """
    assert EvalItem("g", "gsm8k", "1-1?", final_number=0).final_number == 0


def test_bfcl_item_keeps_calls_and_tools() -> None:
    """
    A BFCL item stores the expected calls and the tool schemas.

    :returns: Nothing. Passes when both are kept.
    :rtype: None
    """
    tools = ('{"type": "function"}',)
    item = EvalItem("bfcl-1", "bfcl", "Weather?", calls=(CALL,), tools=tools)
    assert item.calls == (CALL,)
    assert item.tools == tools


def test_item_is_frozen() -> None:
    """
    An item cannot be changed after it is built.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    item = ifeval_item()
    with pytest.raises(FrozenInstanceError):
        item.prompt = "other"  # type: ignore[misc]


def test_item_is_hashable() -> None:
    """
    Items hold only immutable values, so they can be set members.

    :returns: Nothing. Passes when equal items collapse in a set.
    :rtype: None
    """
    assert len({ifeval_item(), ifeval_item()}) == 1


@pytest.mark.parametrize("field", ["item_id", "prompt"])
def test_item_rejects_a_blank_text_field(field: str) -> None:
    """
    A blank id or prompt is refused, naming the field.

    :param str field: The field set to blank.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        ifeval_item(**{field: "  "})


def test_item_rejects_an_unknown_suite() -> None:
    """
    A suite outside EVAL_SUITES is refused.

    :returns: Nothing. Passes when ValueError mentions suite.
    :rtype: None
    """
    with pytest.raises(ValueError, match="suite"):
        ifeval_item(suite="mmlu")


def test_ifeval_item_needs_an_instruction() -> None:
    """
    An IFEval item with no instructions is refused.

    :returns: Nothing. Passes when ValueError mentions instructions.
    :rtype: None
    """
    with pytest.raises(ValueError, match="instructions"):
        ifeval_item(instructions=())


def test_gsm8k_item_needs_a_final_number() -> None:
    """
    A GSM8K item with no final number is refused.

    :returns: Nothing. Passes when ValueError mentions final_number.
    :rtype: None
    """
    with pytest.raises(ValueError, match="final_number"):
        EvalItem("gsm8k-1", "gsm8k", "2+2?")


def test_bfcl_item_needs_a_call_and_a_tool() -> None:
    """
    A BFCL item needs at least one expected call and one tool schema.

    :returns: Nothing. Passes when each omission raises ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="calls"):
        EvalItem("b", "bfcl", "Weather?", tools=("{}",))
    with pytest.raises(ValueError, match="tools"):
        EvalItem("b", "bfcl", "Weather?", calls=(CALL,))


def test_expected_instruction_rejects_a_blank_id() -> None:
    """
    An instruction with a blank id is refused.

    :returns: Nothing. Passes when ValueError mentions instruction_id.
    :rtype: None
    """
    with pytest.raises(ValueError, match="instruction_id"):
        ExpectedInstruction(" ")


def test_expected_call_rejects_a_blank_name() -> None:
    """
    A call with a blank function name is refused.

    :returns: Nothing. Passes when ValueError mentions name.
    :rtype: None
    """
    with pytest.raises(ValueError, match="name"):
        ExpectedCall(" ")


def test_result_keeps_its_fields_and_defaults() -> None:
    """
    A result stores what was given and defaults the optional fields.

    :returns: Nothing. Passes when fields are kept and defaults are
        empty or None.
    :rtype: None
    """
    out = result()
    assert (out.item_id, out.suite, out.passed) == ("gsm8k-1", "gsm8k", True)
    assert (out.detail, out.model, out.at) == (
        "18 == 18",
        "qwen3-1.7b-q8_0",
        NOW,
    )
    assert out.preset == ""
    assert out.think is None
    assert out.completion_tokens is None
    assert out.server_build == ""


def test_result_is_frozen() -> None:
    """
    A result cannot be changed after it is built.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    with pytest.raises(FrozenInstanceError):
        result().passed = False  # type: ignore[misc]


@pytest.mark.parametrize("field", ["item_id", "model"])
def test_result_rejects_a_blank_text_field(field: str) -> None:
    """
    A blank item id or model is refused, naming the field.

    :param str field: The field set to blank.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        result(**{field: ""})


def test_result_rejects_an_unknown_suite() -> None:
    """
    A suite outside EVAL_SUITES is refused.

    :returns: Nothing. Passes when ValueError mentions suite.
    :rtype: None
    """
    with pytest.raises(ValueError, match="suite"):
        result(suite="mmlu")


def test_result_rejects_negative_completion_tokens() -> None:
    """
    A negative token count is refused; zero is allowed.

    :returns: Nothing. Passes when -1 raises and 0 is kept.
    :rtype: None
    """
    with pytest.raises(ValueError, match="completion_tokens"):
        result(completion_tokens=-1)
    assert result(completion_tokens=0).completion_tokens == 0


def test_result_rejects_a_long_or_multiline_detail() -> None:
    """
    The detail must stay one short line.

    :returns: Nothing. Passes when a newline and 201 characters raise
        and 200 characters are kept.
    :rtype: None
    """
    with pytest.raises(ValueError, match="detail"):
        result(detail="a\nb")
    with pytest.raises(ValueError, match="detail"):
        result(detail="x" * 201)
    assert len(result(detail="x" * 200).detail) == 200


def test_one_line_joins_lines_and_cuts_at_the_limit() -> None:
    """
    A detail text is folded onto one line and cut to 200 characters.

    :returns: Nothing. Passes when blanks collapse and the cut is exact.
    :rtype: None
    """
    assert one_line("a\n  b\t c") == "a b c"
    assert len(one_line("x" * 500)) == 200
    assert one_line("y" * 200) == "y" * 200
    EvalResult("i", "gsm8k", True, one_line("z\n" * 300), "m", NOW)


BAD_FIELDS = (
    (lambda: ExpectedInstruction(" "), "instruction_id must not be blank"),
    (lambda: ExpectedCall(" "), "name must not be blank"),
    (lambda: ifeval_item(item_id=" "), "item_id must not be blank"),
    (lambda: ifeval_item(prompt=" "), "prompt must not be blank"),
    (
        lambda: ifeval_item(instructions=()),
        "instructions must not be empty for ifeval",
    ),
    (
        lambda: EvalItem("g", "gsm8k", "q"),
        "final_number is required for gsm8k",
    ),
    (
        lambda: EvalItem("b", "bfcl", "q", tools=("{}",)),
        "calls must not be empty for bfcl",
    ),
    (
        lambda: EvalItem("b", "bfcl", "q", calls=(CALL,)),
        "tools must not be empty for bfcl",
    ),
    (lambda: result(item_id=" "), "item_id must not be blank"),
    (lambda: result(model=" "), "model must not be blank"),
    (
        lambda: result(detail="x" * 201),
        "detail must be one line of 200 characters",
    ),
    (
        lambda: result(completion_tokens=-1),
        "completion_tokens must be 0 or greater",
    ),
)


@pytest.mark.parametrize(("build", "message"), BAD_FIELDS)
def test_each_invalid_value_has_its_exact_message(
    build: Callable[[], object], message: str
) -> None:
    """
    The error text of each rule is the sentence the user will read.

    :param Callable[[], object] build: Builds the invalid entity.
    :param str message: The expected message.
    :returns: Nothing. Passes when the ValueError holds that message.
    :rtype: None
    """
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_a_result_mode_is_empty_or_a_known_word() -> None:
    """
    The run mode is a known word (quick, full or quick-stopped) or empty
    (an old row); anything else is refused.

    :returns: None when quick, full and empty are accepted, and another
        word raises ValueError naming the field.
    :rtype: None
    """
    when = datetime(2026, 12, 22, tzinfo=UTC)
    for mode in ("", "quick", "full", "quick-stopped"):
        EvalResult("a", "gsm8k", True, "d", "m", when, mode=mode)
    with pytest.raises(ValueError, match="mode"):
        EvalResult("a", "gsm8k", True, "d", "m", when, mode="fast")
