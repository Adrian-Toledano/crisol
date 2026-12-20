"""Tests for the strict IFEval checkers, with hand-written strings."""

from pathlib import Path

import pytest

from crisol.application.evals.ifeval import load_ifeval_items
from crisol.application.evals.ifeval_checks import (
    CHECKED_IDS,
    InstructionCheck,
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
    # Boundaries found by the mutation pass.
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 1},
        "**bold**",
        True,
    ),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 2},
        "**bold**",
        False,
    ),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 1},
        "*X*",
        True,
    ),
    ("detectable_format:title", {}, "<<X>>\nbody", True),
    ("startend:quotation", {}, '""', True),
    ("detectable_format:json_format", {}, '```Json\n{"a": 1}\n```', True),
    ("detectable_format:json_format", {}, '```JSON\n{"a": 1}\n```', True),
    ("detectable_format:json_format", {}, '```\n{"a": 1}\n```', True),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 3},
        "one\n***\n***\ntwo",
        False,
    ),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "one\n***\ntwo\n***",
        True,
    ),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "***\none\n***\ntwo",
        True,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 3, "first_word": "a"},
        "a\n\nb",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "b"},
        "a\n\n\n\nb",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 1, "nth_paragraph": 1, "first_word": "hello"},
        "\n\nHello",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 1, "nth_paragraph": 1, "first_word": "hello"},
        "'Hello' there",
        True,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 1, "nth_paragraph": 1, "first_word": "xylo"},
        "'Xylo is here",
        True,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 1, "nth_paragraph": 1, "first_word": "xylo"},
        '"Xylo is here',
        True,
    ),
    ("combination:two_responses", {}, "one ****** two ******", True),
    ("combination:two_responses", {}, "****** one ****** two", True),
    (
        "startend:end_checker",
        {"end_phrase": "is X"},
        "This is X",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "body\np. s. spaced",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.P.S"},
        "body\np. p. s spaced",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "body\nP.S. a line\nand more text after it",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "NB:"},
        "body\nnb: a note",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "NB:"},
        "body only",
        False,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S"},
        "body\npxs not a marker",
        False,
    ),
)

# (instruction id, kwargs, answer, passed, detail): the exact one-line
# reasons the report shows, for answers that are hand-written.
DETAIL_CASES: tuple[tuple[str, Kwargs, str, bool, str], ...] = (
    ("punctuation:no_comma", {}, "a, b", False, "commas must be absent"),
    (
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 2},
        "*a*",
        False,
        "highlights: 1, need at least 2",
    ),
    (
        "detectable_content:number_placeholders",
        {"num_placeholders": 2},
        "[a]",
        False,
        "placeholders: 1, need at least 2",
    ),
    (
        "combination:repeat_prompt",
        {"prompt_to_repeat": "Hi"},
        "No",
        False,
        "must start with prompt",
    ),
    ("detectable_format:title", {}, "none", False, "a <<title>> is needed"),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Section", "num_sections": 2},
        "Section 1 a",
        False,
        "sections: 1, need at least 2",
    ),
    (
        "startend:quotation",
        {},
        "plain",
        False,
        "answer must be wrapped in double quotes",
    ),
    (
        "keywords:frequency",
        {"keyword": "cat", "frequency": 2, "relation": AT_LEAST},
        "cat",
        False,
        "keyword occurrences: 1, need at least 2",
    ),
    (
        "keywords:letter_frequency",
        {"letter": "a", "let_frequency": 2, "let_relation": LESS_THAN},
        "aaa",
        False,
        "letter 'a': 3, need less than 2",
    ),
    (
        "detectable_format:json_format",
        {},
        "nope",
        False,
        "answer is not valid JSON",
    ),
    ("detectable_format:json_format", {}, "{}", True, "valid JSON"),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "a\n***\n***\nb",
        False,
        "blank paragraph between dividers",
    ),
    (
        "combination:two_responses",
        {},
        "a ****** ****** b",
        False,
        "blank response between separators",
    ),
    (
        "startend:end_checker",
        {"end_phrase": "bye"},
        "hello",
        False,
        "answer must end with the phrase",
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "none",
        False,
        "a postscript is needed",
    ),
    (
        "detectable_format:constrained_response",
        {},
        "Yes",
        False,
        "one of the fixed answers is needed",
    ),
    (
        "length_constraints:number_words",
        {"num_words": 3, "relation": AT_LEAST},
        "a b",
        False,
        "words: 2, need at least 3",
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


@pytest.mark.parametrize(
    ("name", "kwargs", "answer", "passed", "detail"), DETAIL_CASES
)
def test_each_checker_gives_its_reason(
    name: str, kwargs: Kwargs, answer: str, passed: bool, detail: str
) -> None:
    """
    The reason shown in the report is the one of the checker.

    :param str name: The instruction id.
    :param Kwargs kwargs: The instruction arguments.
    :param str answer: A fixture answer.
    :param bool passed: Whether the answer should pass.
    :param str detail: The expected one-line reason.
    :returns: None; a pass means the check carries the id, verdict and
        reason.
    :rtype: None
    """
    check = check_ifeval(make_item(((name, kwargs),)), answer).checks[0]
    assert (check.instruction_id, check.passed, check.detail) == (
        name,
        passed,
        detail,
    )


def test_an_empty_answer_says_so_in_the_check() -> None:
    """
    The check of a blank answer names the instruction and the reason.

    :returns: None; a pass means a failed check with the id and
        "empty answer".
    :rtype: None
    """
    item = make_item((("punctuation:no_comma", {}),))
    check = check_ifeval(item, " ").checks[0]
    assert check == InstructionCheck(
        "punctuation:no_comma", False, "empty answer"
    )


@pytest.mark.parametrize(
    ("name", "kwargs", "message"),
    [
        (
            "length_constraints:number_words",
            {"num_words": True, "relation": AT_LEAST},
            "num_words must be an integer",
        ),
        (
            "length_constraints:number_words",
            {"num_words": "3", "relation": AT_LEAST},
            "num_words must be an integer",
        ),
        (
            "length_constraints:number_words",
            {"num_words": 3, "relation": 5},
            "relation must be text",
        ),
        (
            "keywords:existence",
            {"keywords": "apple"},
            "keywords must be a list of text",
        ),
        (
            "keywords:existence",
            {"keywords": ("apple", 3)},
            "keywords must be a list of text",
        ),
    ],
)
def test_a_badly_typed_argument_names_itself(
    name: str, kwargs: Kwargs, message: str
) -> None:
    """
    An argument of the wrong type is an error that names it.

    :param str name: The instruction id.
    :param Kwargs kwargs: The wrongly typed arguments.
    :param str message: What the error says.
    :returns: None; a pass means a ValueError with that message.
    :rtype: None
    """
    with pytest.raises(ValueError, match=message):
        check_ifeval(make_item(((name, kwargs),)), "one two three")


# (instruction id, kwargs, answer, expected pass) for the edge rules of
# the mutation review. Strings are fixtures.
EDGE_CASES: tuple[tuple[str, Kwargs, str, bool], ...] = (
    (
        "keywords:forbidden_words",
        {"forbidden_words": ("bad", "evil", "vile")},
        "all fine, but evil here",
        False,
    ),
    (
        "keywords:forbidden_words",
        {"forbidden_words": ("bad", "evil", "vile")},
        "only the vile one",
        False,
    ),
    (
        "detectable_format:number_bullet_lists",
        {"num_bullets": 1},
        "* one\n**bold**\nplain",
        True,
    ),
    (
        "detectable_format:number_bullet_lists",
        {"num_bullets": 2},
        "- one\n- two",
        True,
    ),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Section", "num_sections": 3},
        "Section 1\na\nSection 2\nb",
        False,
    ),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Part+", "num_sections": 2},
        "Part+ 1\na\nPart+ 2\nb",
        True,
    ),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Part+", "num_sections": 2},
        "Parttt 1\na\nParttt 2\nb",
        False,
    ),
    (
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "a *** b",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "P. S. first line is the note",
        True,
    ),
    (
        "detectable_content:postscript",
        {"postscript_marker": "P.S."},
        "line one\nline two\nline three\nP.S. last",
        True,
    ),
    (
        "length_constraints:number_words",
        {"num_words": 4, "relation": AT_LEAST},
        "well-known don't",
        True,
    ),
    (
        "length_constraints:number_words",
        {"num_words": 5, "relation": AT_LEAST},
        "well-known don't",
        False,
    ),
)


@pytest.mark.parametrize(("name", "kwargs", "answer", "expected"), EDGE_CASES)
def test_edge_rules_of_the_checkers(
    name: str, kwargs: Kwargs, answer: str, expected: bool
) -> None:
    """
    Each edge rule of a checker decides the hand-written string.

    :param str name: The instruction id.
    :param Kwargs kwargs: The instruction arguments.
    :param str answer: A fixture answer.
    :param bool expected: Whether the answer should pass.
    :returns: None; a pass means the verdict equals `expected`.
    :rtype: None
    """
    verdict = check_ifeval(make_item(((name, kwargs),)), answer)
    assert verdict.passed is expected, verdict.checks[0].detail
