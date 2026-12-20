"""Tests for the strict IFEval checkers, with hand-written strings."""

from pathlib import Path

import pytest

from crisol.application.evals.ifeval import load_ifeval_items
from crisol.application.evals.ifeval_checks import (
    CHECKED_IDS,
    check_ifeval,
)
from crisol.domain.evals import AnswerValue, EvalItem, ExpectedInstruction

PROMPTS = (
    Path(__file__).resolve().parents[4]
    / "config"
    / "bench"
    / "ifeval"
    / "prompts.jsonl"
)

type Kwargs = dict[str, AnswerValue]

AT_LEAST = "at least"
LESS_THAN = "less than"

# (instruction id, kwargs, answer, expected pass). Strings are fixtures.
CASES: tuple[tuple[str, Kwargs, str, bool], ...] = (
    ("punctuation:no_comma", {}, "No commas here.", True),
    ("punctuation:no_comma", {}, "One, comma.", False),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 2},
        "*one* and *two*",
        True,
    ),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 2},
        "*one* only",
        False,
    ),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 1},
        "** ** is blank",
        False,
    ),
    (
        "detectable_content:number_placeholders",
        {"num_placeholders": 2},
        "Dear [name], see [address].",
        True,
    ),
    (
        "detectable_content:number_placeholders",
        {"num_placeholders": 2},
        "Dear [name].",
        False,
    ),
    (
        "combination:repeat_prompt",
        {"prompt_to_repeat": "Say hi."},
        "  say HI. Hello there",
        True,
    ),
    (
        "combination:repeat_prompt",
        {"prompt_to_repeat": "Say hi."},
        "Sure. Say hi.",
        False,
    ),
    ("detectable_format:title", {}, "<<A title>>\nbody", True),
    ("detectable_format:title", {}, "<< >>\nbody", False),
    ("detectable_format:title", {}, "no title", False),
    (
        "detectable_format:number_bullet_lists",
        {"num_bullets": 2},
        "* one\n* two",
        True,
    ),
    (
        "detectable_format:number_bullet_lists",
        {"num_bullets": 2},
        "- one\n* two\n- three",
        False,
    ),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Section", "num_sections": 2},
        "Section 1\na\nSection 2\nb",
        True,
    ),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "SECTION", "num_sections": 2},
        "Section 1\na\nSection 2\nb",
        False,
    ),
    ("startend:quotation", {}, ' "wrapped" ', True),
    ("startend:quotation", {}, '"open only', False),
    ("startend:quotation", {}, '"', False),
    (
        "keywords:existence",
        {"keywords": ("Apple", "pear")},
        "an apple and a PEAR",
        True,
    ),
    (
        "keywords:existence",
        {"keywords": ("apple", "pear")},
        "an apple",
        False,
    ),
    (
        "keywords:frequency",
        {"keyword": "cat", "frequency": 2, "relation": AT_LEAST},
        "cat Cat",
        True,
    ),
    (
        "keywords:frequency",
        {"keyword": "cat", "frequency": 2, "relation": AT_LEAST},
        "cat",
        False,
    ),
    (
        "keywords:frequency",
        {"keyword": "cat", "frequency": 2, "relation": LESS_THAN},
        "cat cat",
        False,
    ),
    (
        "keywords:frequency",
        {"keyword": "cat", "frequency": 2, "relation": LESS_THAN},
        "cat",
        True,
    ),
    (
        "keywords:forbidden_words",
        {"forbidden_words": ("bad", "evil")},
        "all good here",
        True,
    ),
    (
        "keywords:forbidden_words",
        {"forbidden_words": ("bad",)},
        "That is BAD.",
        False,
    ),
    (
        "keywords:forbidden_words",
        {"forbidden_words": ("bad",)},
        "badminton is fine",
        True,
    ),
    (
        "keywords:letter_frequency",
        {"letter": "a", "let_frequency": 3, "let_relation": AT_LEAST},
        "aAa",
        True,
    ),
    (
        "keywords:letter_frequency",
        {"letter": "a", "let_frequency": 3, "let_relation": AT_LEAST},
        "aa",
        False,
    ),
    (
        "keywords:letter_frequency",
        {"letter": "a", "let_frequency": 3, "let_relation": LESS_THAN},
        "aaa",
        False,
    ),
    (
        "keywords:letter_frequency",
        {"letter": "!", "let_frequency": 2, "let_relation": AT_LEAST},
        "wow! yes!",
        True,
    ),
    ("detectable_format:json_format", {}, '{"a": 1}', True),
    ("detectable_format:json_format", {}, '```json\n{"a": 1}\n```', True),
    ("detectable_format:json_format", {}, "not json", False),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "one\n***\ntwo",
        True,
    ),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "one\n***\n***\ntwo",
        False,
    ),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "one\n***\ntwo\n***\nthree",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "Hello"},
        'first one\n\n"Hello, world',
        True,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "hello"},
        "first one\n\nworld hello",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 1, "first_word": "first"},
        "first one\n\nsecond\n\nthird",
        False,
    ),
    (
        "combination:two_responses",
        {},
        "one ****** two",
        True,
    ),
    ("combination:two_responses", {}, "same ****** same", False),
    ("combination:two_responses", {}, "only one", False),
    (
        "combination:two_responses",
        {},
        "a ****** ****** b",
        False,
    ),
    (
        "startend:end_checker",
        {"end_phrase": "Any questions?"},
        '  Done. "any questions?"  ',
        True,
    ),
    (
        "startend:end_checker",
        {"end_phrase": "Any questions?"},
        "Any questions? Thanks",
        False,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "body\nP.S. also this",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.P.S"},
        "body\np.p.s and more",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "body only",
        False,
    ),
    (
        "detectable_format:constrained_response",
        {},
        " My answer is maybe. ",
        True,
    ),
    ("detectable_format:constrained_response", {}, "Yes", False),
    (
        "length_constraints:number_words",
        {"num_words": 3, "relation": AT_LEAST},
        "one two three",
        True,
    ),
    (
        "length_constraints:number_words",
        {"num_words": 3, "relation": AT_LEAST},
        "one two",
        False,
    ),
    (
        "length_constraints:number_words",
        {"num_words": 3, "relation": LESS_THAN},
        "one two three",
        False,
    ),
    (
        "length_constraints:number_words",
        {"num_words": 3, "relation": LESS_THAN},
        "one two",
        True,
    ),
)


def make_item(
    instructions: tuple[tuple[str, Kwargs], ...],
    prompt: str = "A prompt.",
) -> EvalItem:
    """
    Build an IFEval item from (id, kwargs) pairs.

    :param tuple[tuple[str, Kwargs], ...] instructions: The instructions.
    :param str prompt: The prompt text.
    :returns: The item.
    :rtype: EvalItem
    """
    expected = tuple(
        ExpectedInstruction(name, tuple(kwargs.items()))
        for name, kwargs in instructions
    )
    return EvalItem("ifeval-1", "ifeval", prompt, instructions=expected)


@pytest.mark.parametrize(("name", "kwargs", "answer", "expected"), CASES)
def test_checker_decides_each_instruction(
    name: str, kwargs: Kwargs, answer: str, expected: bool
) -> None:
    """
    Each checker accepts and rejects the hand-written strings.

    :param str name: The instruction id.
    :param Kwargs kwargs: The instruction arguments.
    :param str answer: A fixture answer.
    :param bool expected: Whether the answer should pass.
    :returns: None; a pass means the verdict equals `expected`.
    :rtype: None
    """
    verdict = check_ifeval(make_item(((name, kwargs),)), answer)
    assert verdict.passed is expected
    assert verdict.checks[0].instruction_id == name
    assert "\n" not in verdict.checks[0].detail
    assert len(verdict.checks[0].detail) <= 200


def test_every_checked_id_has_a_case_that_passes_and_one_that_fails() -> None:
    """
    The case table covers both outcomes of all 20 ids.

    :returns: None; a pass means each id has a pass and a fail case.
    :rtype: None
    """
    for name in CHECKED_IDS:
        outcomes = {case[3] for case in CASES if case[0] == name}
        assert outcomes == {True, False}, name


def test_a_prompt_passes_only_if_all_instructions_pass() -> None:
    """
    Strict scoring: one failing instruction fails the prompt.

    :returns: None; a pass means the verdict and each check are right.
    :rtype: None
    """
    item = make_item(
        (
            ("punctuation:no_comma", {}),
            ("detectable_format:title", {}),
        )
    )
    verdict = check_ifeval(item, "<<T>> no commas")
    assert verdict.passed is True
    failing = check_ifeval(item, "<<T>> a, b")
    assert failing.passed is False
    assert [check.passed for check in failing.checks] == [False, True]


def test_empty_answer_fails() -> None:
    """
    An empty or blank answer fails even when a rule would pass it.

    :returns: None; a pass means both answers fail.
    :rtype: None
    """
    item = make_item((("punctuation:no_comma", {}),))
    assert check_ifeval(item, "").passed is False
    assert check_ifeval(item, "  \n").passed is False


def test_unknown_instruction_id_raises() -> None:
    """
    An id without a checker is an error, never a silent pass.

    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    item = make_item((("change_case:english_lowercase", {}),))
    with pytest.raises(ValueError, match="change_case"):
        check_ifeval(item, "text")


def test_unknown_relation_raises() -> None:
    """
    A relation other than the two supported ones is an error.

    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    item = make_item(
        (
            (
                "length_constraints:number_words",
                {"num_words": 3, "relation": "exactly"},
            ),
        )
    )
    with pytest.raises(ValueError, match="relation"):
        check_ifeval(item, "one two three")


def test_every_id_in_the_shipped_subset_has_a_checker() -> None:
    """
    No shipped item uses an id the checkers do not know.

    :returns: None; a pass means all ids are in `CHECKED_IDS` and every
        shipped item can be checked without error.
    :rtype: None
    """
    items = load_ifeval_items(PROMPTS)
    used = {
        instruction.instruction_id
        for item in items
        for instruction in item.instructions
    }
    assert used <= CHECKED_IDS
    assert len(CHECKED_IDS) == 20
    for item in items:
        check_ifeval(item, "some text")
