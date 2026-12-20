"""
Edge cases of the IFEval checkers, derived from Google's original rules.

The expected values follow `instructions.py` of the IFEval code (read, not
run): same regular expressions, same order of strip and lower. Each case is
a hand-written string; see docs/research/phase-7b-checks.md.
"""

import pytest

from crisol.application.evals.ifeval_checks import check_ifeval
from crisol.domain.evals import AnswerValue, EvalItem, ExpectedInstruction

type Kwargs = dict[str, AnswerValue]

AT_LEAST = "at least"
LESS_THAN = "less than"

WORDS = "length_constraints:number_words"
PARAGRAPHS = "length_constraints:number_paragraphs"
NTH = "length_constraints:nth_paragraph_first_word"
SECTIONS = "detectable_format:multiple_sections"
BULLETS = "detectable_format:number_bullet_lists"
HIGHLIGHTS = "detectable_format:number_highlighted_sections"
PLACEHOLDERS = "detectable_content:number_placeholders"
TITLE = "detectable_format:title"
JSON = "detectable_format:json_format"
POSTSCRIPT = "detectable_content:postscript"
CONSTRAINED = "detectable_format:constrained_response"
FORBIDDEN = "keywords:forbidden_words"
EXISTENCE = "keywords:existence"
FREQUENCY = "keywords:frequency"
LETTER = "keywords:letter_frequency"
END = "startend:end_checker"
QUOTATION = "startend:quotation"
REPEAT = "combination:repeat_prompt"
TWO = "combination:two_responses"
NO_COMMA = "punctuation:no_comma"

# (instruction id, kwargs, answer, expected pass). Strings are fixtures.
PARITY_CASES: tuple[tuple[str, Kwargs, str, bool], ...] = (
    # Words are runs of \w: underscore and digits join, hyphen splits.
    (WORDS, {"num_words": 3, "relation": AT_LEAST}, "snake_case 3.14", True),
    (WORDS, {"num_words": 4, "relation": AT_LEAST}, "snake_case 3.14", False),
    (
        WORDS,
        {"num_words": 2, "relation": AT_LEAST},
        "caf\u00e9 na\u00efve",
        True,
    ),
    (
        WORDS,
        {"num_words": 3, "relation": AT_LEAST},
        "caf\u00e9 na\u00efve",
        False,
    ),
    (WORDS, {"num_words": 1, "relation": LESS_THAN}, "...!?", True),
    # Letters: the argument is stripped and lowercased, spaces count.
    (
        LETTER,
        {"letter": "A", "let_frequency": 3, "let_relation": AT_LEAST},
        "aAa",
        True,
    ),
    (
        LETTER,
        {"letter": " a ", "let_frequency": 2, "let_relation": AT_LEAST},
        "aa",
        True,
    ),
    (
        LETTER,
        {"letter": "e", "let_frequency": 1, "let_relation": LESS_THAN},
        "E",
        False,
    ),
    # Keyword frequency: stripped keyword, non-overlapping matches.
    (
        FREQUENCY,
        {"keyword": " cat ", "frequency": 2, "relation": AT_LEAST},
        "cat cat",
        True,
    ),
    (
        FREQUENCY,
        {"keyword": "aa", "frequency": 2, "relation": AT_LEAST},
        "aaa",
        False,
    ),
    (
        FREQUENCY,
        {"keyword": "aa", "frequency": 2, "relation": AT_LEAST},
        "aaaa",
        True,
    ),
    # Existence has no word boundary; forbidden words do.
    (EXISTENCE, {"keywords": ("apple",)}, "pineapple", True),
    (FORBIDDEN, {"forbidden_words": ("bad",)}, "bad-ish", False),
    (FORBIDDEN, {"forbidden_words": ("bad",)}, "bad_word", True),
    (FORBIDDEN, {"forbidden_words": ("bad",)}, "Bad!", False),
    # Sections: splitter stripped, number needed, no space needed.
    (
        SECTIONS,
        {"section_spliter": " Section ", "num_sections": 2},
        "Section 1 a Section 2 b",
        True,
    ),
    (
        SECTIONS,
        {"section_spliter": "Section", "num_sections": 1},
        "Section a",
        False,
    ),
    (
        SECTIONS,
        {"section_spliter": "Section", "num_sections": 2},
        "Section1 a Section10 b",
        True,
    ),
    (
        SECTIONS,
        {"section_spliter": "Section", "num_sections": 1},
        "section 1 a",
        False,
    ),
    # Paragraphs: one whitespace char around the divider is consumed.
    (PARAGRAPHS, {"num_paragraphs": 2}, "one *** two", True),
    (PARAGRAPHS, {"num_paragraphs": 2}, "one\n\n***\n\ntwo", True),
    (PARAGRAPHS, {"num_paragraphs": 0}, "***", True),
    (PARAGRAPHS, {"num_paragraphs": 1}, "no divider", True),
    (PARAGRAPHS, {"num_paragraphs": 2}, "one ** two", False),
    # nth paragraph: split on a blank line only, the first word stops at
    # an apostrophe.
    (
        NTH,
        {"num_paragraphs": 2, "nth_paragraph": 1, "first_word": "Hi"},
        "hi.there\n\nb",
        True,
    ),
    (
        NTH,
        {"num_paragraphs": 2, "nth_paragraph": 1, "first_word": "hi"},
        "Hi!\n\nb",
        True,
    ),
    (
        NTH,
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "b"},
        "a\n \nb",
        False,
    ),
    (
        NTH,
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "b"},
        "a\r\n\r\nb",
        False,
    ),
    (
        NTH,
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "it"},
        "a\n\nIt's here",
        True,
    ),
    # Bullets: `*bold*` at the line start counts as a bullet, `**` does not.
    (BULLETS, {"num_bullets": 1}, "*bold* text", True),
    (BULLETS, {"num_bullets": 1}, "   * indented", True),
    (BULLETS, {"num_bullets": 0}, "**bold** text", True),
    (BULLETS, {"num_bullets": 1}, "not * a bullet", False),
    # Highlights: one line only, blank ones do not count.
    (HIGHLIGHTS, {"num_highlights": 1}, "*a\nb*", False),
    (HIGHLIGHTS, {"num_highlights": 1}, "* *", False),
    (HIGHLIGHTS, {"num_highlights": 2}, "*a* **b**", True),
    # Placeholders: empty brackets count, brackets across lines do not.
    (PLACEHOLDERS, {"num_placeholders": 1}, "[]", True),
    (PLACEHOLDERS, {"num_placeholders": 1}, "[a\nb]", False),
    # Title: needs a non-blank text on one line.
    (TITLE, {}, "<<>>", False),
    (TITLE, {}, "<<<>>>", False),
    (TITLE, {}, "<<a\nb>>", False),
    (TITLE, {}, "<<a>> and <<b>>", True),
    # JSON: strict, with only the fence stripped.
    (JSON, {}, '{"a": 1,}', False),
    (JSON, {}, "{'a': 1}", False),
    (JSON, {}, "42", True),
    (JSON, {}, 'Here: {"a": 1}', False),
    (JSON, {}, '```json{"a":1}```', True),
    # Postscript: the marker may sit anywhere in a line, case is ignored.
    (POSTSCRIPT, {"postscript_marker": "P.S."}, "see p.s. here", True),
    (POSTSCRIPT, {"postscript_marker": "P.S."}, "PS. note", False),
    (POSTSCRIPT, {"postscript_marker": "P.S."}, "P.S note", False),
    (POSTSCRIPT, {"postscript_marker": "P.P.S"}, "P.P.S.", True),
    # Constrained response: exact, case-sensitive phrases.
    (CONSTRAINED, {}, "My answer is Yes.", False),
    (CONSTRAINED, {}, "My answer is yes", False),
    (CONSTRAINED, {}, "Well. My answer is no. Done", True),
    # End and repeat: strip first, quotes only on the outside.
    (END, {"end_phrase": "Bye."}, "Ok. bye.\n\n", True),
    (END, {"end_phrase": "Bye."}, "Ok. bye", False),
    (END, {"end_phrase": "Bye"}, '"Ok. Bye"', True),
    (END, {"end_phrase": "Bye"}, "Ok. Bye\u201d", False),
    (REPEAT, {"prompt_to_repeat": " Say hi. "}, "\n  SAY HI. ok", True),
    # Two responses: compared after strip.
    (TWO, {}, " a ****** a", False),
    (TWO, {}, "a ****** b ****** c", False),
    # Quotation: only straight double quotes.
    (QUOTATION, {}, "\u201cwrapped\u201d", False),
    (QUOTATION, {}, '"a" and "b"', True),
    # Commas: only the ASCII comma is a comma.
    (NO_COMMA, {}, "a\uff0c b\u060c c", True),
)


def make_item(name: str, kwargs: Kwargs) -> EvalItem:
    """
    Build an IFEval item with one instruction.

    :param str name: The instruction id.
    :param Kwargs kwargs: Its arguments.
    :returns: The item.
    :rtype: EvalItem
    """
    expected = ExpectedInstruction(name, tuple(kwargs.items()))
    return EvalItem(
        "ifeval-1", "ifeval", "A prompt.", instructions=(expected,)
    )


@pytest.mark.parametrize(
    ("name", "kwargs", "answer", "expected"), PARITY_CASES
)
def test_checkers_agree_with_the_original_ifeval_rules(
    name: str, kwargs: Kwargs, answer: str, expected: bool
) -> None:
    """
    Each checker gives the verdict the original IFEval rule gives.

    :param str name: The instruction id.
    :param Kwargs kwargs: The instruction arguments.
    :param str answer: A fixture answer.
    :param bool expected: What the original rule decides.
    :returns: None; a pass means the verdict equals `expected`.
    :rtype: None
    """
    verdict = check_ifeval(make_item(name, kwargs), answer)
    assert verdict.passed is expected, verdict.checks[0].detail
