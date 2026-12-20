"""
Strict checkers for the easy IFEval instructions.

These rules are a port of the checks in `instructions.py` of the IFEval
code at https://github.com/google-research/google-research/tree/master/
instruction_following_eval (Copyright The Google Research Authors,
Apache License 2.0). Only the strict check is kept, written with the
standard library (no absl, langdetect, nltk). Differences from the
source: keywords are matched as literal text, not as regular
expressions; a `letter` that is not a-z (the source would swap it
for a random letter) is counted as the literal character; and the
postscript marker, when it is neither `P.S.` nor `P.P.S`, is escaped with
`re.escape(marker.lower())` (the source builds the pattern from the marker
unescaped, so a marker with regex characters would act as a pattern); the
section splitter and the forbidden words are escaped the same way.
"""

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.evals import AnswerValue, EvalItem, one_line

AT_LEAST = "at least"
LESS_THAN = "less than"
RELATIONS = (LESS_THAN, AT_LEAST)
CONSTRAINED_OPTIONS = (
    "My answer is yes.",
    "My answer is no.",
    "My answer is maybe.",
)
BULLET_PATTERNS = (r"^\s*\*[^\*].*$", r"^\s*-.*$")
FIRST_WORD_PUNCTUATION = frozenset({".", ",", "?", "!", "'", '"'})

type Args = dict[str, AnswerValue]
type Outcome = tuple[bool, str]
type Checker = Callable[[str, Args], Outcome]


@dataclass(frozen=True, slots=True)
class InstructionCheck:
    """
    The result of one instruction on one answer.

    :ivar str instruction_id: The IFEval id that was checked.
    :ivar bool passed: Whether the answer followed the instruction.
    :ivar str detail: A one-line reason, at most 200 characters.
    """

    instruction_id: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class IFEvalVerdict:
    """
    The strict result of one prompt: it passes only if all checks pass.

    :ivar bool passed: True when every instruction was followed.
    :ivar tuple[InstructionCheck, ...] checks: One check per instruction,
        in the order of the item.
    """

    passed: bool
    checks: tuple[InstructionCheck, ...]


def check_ifeval(item: EvalItem, answer: str) -> IFEvalVerdict:
    """
    Check an answer against every instruction of an IFEval item.

    :param EvalItem item: The item, with its instructions.
    :param str answer: The model's answer text.
    :returns: The strict verdict; an empty answer fails.
    :rtype: IFEvalVerdict
    :raises ValueError: If an instruction id has no checker, an argument is
        missing, or a relation is not supported.
    """
    checks = tuple(
        _check_one(name, dict(kwargs), answer)
        for name, kwargs in (
            (i.instruction_id, i.kwargs) for i in item.instructions
        )
    )
    return IFEvalVerdict(all(c.passed for c in checks), checks)


def _check_one(name: str, args: Args, answer: str) -> InstructionCheck:
    """
    Run the checker of one instruction.

    :param str name: The instruction id.
    :param Args args: The instruction arguments.
    :param str answer: The answer text.
    :returns: The check result.
    :rtype: InstructionCheck
    :raises ValueError: If the id has no checker.
    """
    checker = CHECKERS.get(name)
    if checker is None:
        raise ValueError(f"no checker for instruction id {name}")
    if not answer.strip():
        return InstructionCheck(name, False, "empty answer")
    passed, detail = checker(answer, args)
    return InstructionCheck(name, passed, one_line(detail))


def _int(args: Args, name: str) -> int:
    """
    Read an integer argument.

    :param Args args: The arguments.
    :param str name: The argument name.
    :returns: The value.
    :rtype: int
    :raises ValueError: If it is missing or not an integer.
    """
    value = args.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"argument {name} must be an integer")
    return value


def _str(args: Args, name: str) -> str:
    """
    Read a text argument.

    :param Args args: The arguments.
    :param str name: The argument name.
    :returns: The value.
    :rtype: str
    :raises ValueError: If it is missing or not text.
    """
    value = args.get(name)
    if not isinstance(value, str):
        raise ValueError(f"argument {name} must be text")
    return value


def _strs(args: Args, name: str) -> tuple[str, ...]:
    """
    Read a list-of-text argument.

    :param Args args: The arguments.
    :param str name: The argument name.
    :returns: The values.
    :rtype: tuple[str, ...]
    :raises ValueError: If it is missing or not a list of text.
    """
    value = args.get(name)
    if not isinstance(value, tuple) or not all(
        isinstance(v, str) for v in value
    ):
        raise ValueError(f"argument {name} must be a list of text")
    return tuple(str(v) for v in value)


def _compare(count: int, relation: str, limit: int, what: str) -> Outcome:
    """
    Compare a count with a limit using a supported relation.

    :param int count: The measured count.
    :param str relation: `less than` or `at least`.
    :param int limit: The threshold.
    :param str what: What was counted, for the detail.
    :returns: Whether the relation holds, and a detail.
    :rtype: Outcome
    :raises ValueError: If the relation is not supported.
    """
    if relation not in RELATIONS:
        raise ValueError(f"relation must be one of {RELATIONS}")
    passed = count < limit if relation == LESS_THAN else count >= limit
    return passed, f"{what}: {count}, need {relation} {limit}"


def _check_no_comma(answer: str) -> Outcome:
    """
    No comma anywhere in the answer.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    return "," not in answer, "commas must be absent"


def _check_highlights(answer: str, args: Args) -> Outcome:
    """
    At least N non-blank `*text*` or `**text**` highlights.

    :param str answer: The answer.
    :param Args args: Holds `num_highlights`.
    :returns: The outcome.
    :rtype: Outcome
    """
    singles = re.findall(r"\*[^\n\*]*\*", answer)
    doubles = re.findall(r"\*\*[^\n\*]*\*\*", answer)
    count = sum(1 for s in singles if s.strip("*").strip())
    count += sum(
        1 for d in doubles if d.removeprefix("**").removesuffix("**").strip()
    )
    return _compare(
        count, AT_LEAST, _int(args, "num_highlights"), "highlights"
    )


def _check_placeholders(answer: str, args: Args) -> Outcome:
    """
    At least N `[placeholder]` parts.

    :param str answer: The answer.
    :param Args args: Holds `num_placeholders`.
    :returns: The outcome.
    :rtype: Outcome
    """
    count = len(re.findall(r"\[.*?\]", answer))
    return _compare(
        count, AT_LEAST, _int(args, "num_placeholders"), "placeholders"
    )


def _check_repeat_prompt(answer: str, args: Args) -> Outcome:
    """
    The answer starts with the requested text, ignoring case.

    :param str answer: The answer.
    :param Args args: Holds `prompt_to_repeat`.
    :returns: The outcome.
    :rtype: Outcome
    """
    wanted = _str(args, "prompt_to_repeat").strip().lower()
    return answer.strip().lower().startswith(wanted), "must start with prompt"


def _check_title(answer: str) -> Outcome:
    """
    A non-blank `<<title>>` on one line.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    titles = re.findall(r"<<[^\n]+>>", answer)
    found = any(t.lstrip("<").rstrip(">").strip() for t in titles)
    return found, "a <<title>> is needed"


def _check_bullets(answer: str, args: Args) -> Outcome:
    """
    Exactly N markdown bullet lines (`* x` or `- x`).

    :param str answer: The answer.
    :param Args args: Holds `num_bullets`.
    :returns: The outcome.
    :rtype: Outcome
    """
    count = sum(
        len(re.findall(pattern, answer, flags=re.MULTILINE))
        for pattern in BULLET_PATTERNS
    )
    wanted = _int(args, "num_bullets")
    return count == wanted, f"bullets: {count}, need exactly {wanted}"


def _check_sections(answer: str, args: Args) -> Outcome:
    """
    At least N parts marked `<splitter> <number>`.

    :param str answer: The answer.
    :param Args args: Holds `section_spliter` and `num_sections`.
    :returns: The outcome.
    :rtype: Outcome
    """
    splitter = re.escape(_str(args, "section_spliter").strip())
    parts = re.split(r"\s?" + splitter + r"\s?\d+\s?", answer)
    return _compare(
        len(parts) - 1, AT_LEAST, _int(args, "num_sections"), "sections"
    )


def _check_quotation(answer: str) -> Outcome:
    """
    The whole answer is wrapped in double quotes.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    text = answer.strip()
    wrapped = len(text) > 1 and text[0] == '"' and text[-1] == '"'
    return wrapped, "answer must be wrapped in double quotes"


def _check_existence(answer: str, args: Args) -> Outcome:
    """
    Every keyword appears, ignoring case.

    :param str answer: The answer.
    :param Args args: Holds `keywords`.
    :returns: The outcome.
    :rtype: Outcome
    """
    missing = [
        word
        for word in _strs(args, "keywords")
        if not re.search(re.escape(word), answer, flags=re.IGNORECASE)
    ]
    return not missing, f"missing keywords: {missing}"


def _check_frequency(answer: str, args: Args) -> Outcome:
    """
    A keyword appears at least or fewer than N times, ignoring case.

    :param str answer: The answer.
    :param Args args: Holds `keyword`, `frequency` and `relation`.
    :returns: The outcome.
    :rtype: Outcome
    """
    keyword = _str(args, "keyword").strip()
    count = len(re.findall(re.escape(keyword), answer, flags=re.IGNORECASE))
    return _compare(
        count,
        _str(args, "relation"),
        _int(args, "frequency"),
        "keyword occurrences",
    )


def _check_forbidden(answer: str, args: Args) -> Outcome:
    """
    No forbidden word appears as a whole word, ignoring case.

    :param str answer: The answer.
    :param Args args: Holds `forbidden_words`.
    :returns: The outcome.
    :rtype: Outcome
    """
    found = [
        word
        for word in sorted(set(_strs(args, "forbidden_words")))
        if re.search(r"\b" + re.escape(word) + r"\b", answer, re.IGNORECASE)
    ]
    return not found, f"forbidden words used: {found}"


def _check_letter(answer: str, args: Args) -> Outcome:
    """
    A character appears at least or fewer than N times, ignoring case.

    :param str answer: The answer.
    :param Args args: Holds `letter`, `let_frequency` and `let_relation`.
    :returns: The outcome.
    :rtype: Outcome
    """
    letter = _str(args, "letter").strip().lower()
    count = Counter(answer.lower())[letter]
    return _compare(
        count,
        _str(args, "let_relation"),
        _int(args, "let_frequency"),
        f"letter {letter!r}",
    )


def _check_json(answer: str) -> Outcome:
    """
    The whole answer is JSON, optionally inside a code fence.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    text = answer.strip()
    for prefix in ("```json", "```Json", "```JSON", "```"):
        text = text.removeprefix(prefix)
    text = text.removesuffix("```").strip()
    try:
        json.loads(text)
    except ValueError:
        return False, "answer is not valid JSON"
    return True, "valid JSON"


def _check_paragraphs(answer: str, args: Args) -> Outcome:
    """
    Exactly N paragraphs split by `***`, with no blank one inside.

    :param str answer: The answer.
    :param Args args: Holds `num_paragraphs`.
    :returns: The outcome.
    :rtype: Outcome
    """
    parts = re.split(r"\s?\*\*\*\s?", answer)
    last = len(parts) - 1
    count = len(parts)
    for index, part in enumerate(parts):
        if part.strip():
            continue
        if index not in (0, last):
            return False, "blank paragraph between dividers"
        count -= 1
    wanted = _int(args, "num_paragraphs")
    return count == wanted, f"paragraphs: {count}, need exactly {wanted}"


def _check_nth_first_word(answer: str, args: Args) -> Outcome:
    """
    N paragraphs split by blank lines, the nth starts with a given word.

    :param str answer: The answer.
    :param Args args: Holds `num_paragraphs`, `nth_paragraph` and
        `first_word`.
    :returns: The outcome.
    :rtype: Outcome
    """
    parts = re.split(r"\n\n", answer)
    count = sum(1 for part in parts if part.strip())
    nth = _int(args, "nth_paragraph")
    if nth > count or not parts[nth - 1].strip():
        return False, f"paragraph {nth} does not exist"
    word = _first_word(parts[nth - 1])
    wanted = _str(args, "first_word").lower()
    passed = count == _int(args, "num_paragraphs") and word == wanted
    return passed, f"paragraphs: {count}, first word {word!r}"


def _first_word(paragraph: str) -> str:
    """
    The first word of a paragraph, lowercased, up to the first punctuation.

    :param str paragraph: A non-blank paragraph.
    :returns: The first word.
    :rtype: str
    """
    word = paragraph.strip().split()[0].strip().lstrip("'").lstrip('"')
    letters: list[str] = []
    for letter in word:
        if letter in FIRST_WORD_PUNCTUATION:
            break
        letters.append(letter.lower())
    return "".join(letters)


def _check_two_responses(answer: str) -> Outcome:
    """
    Two different responses separated by `******`.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    parts = answer.split("******")
    last = len(parts) - 1
    valid: list[str] = []
    for index, part in enumerate(parts):
        if part.strip():
            valid.append(part.strip())
        elif index not in (0, last):
            return False, "blank response between separators"
    passed = len(valid) == 2 and valid[0] != valid[1]
    return passed, f"distinct responses found: {len(valid)}"


def _check_end(answer: str, args: Args) -> Outcome:
    """
    The answer ends with a phrase, ignoring case and outer quotes.

    :param str answer: The answer.
    :param Args args: Holds `end_phrase`.
    :returns: The outcome.
    :rtype: Outcome
    """
    phrase = _str(args, "end_phrase").strip().lower()
    text = answer.strip().strip('"').lower()
    return text.endswith(phrase), "answer must end with the phrase"


def _check_postscript(answer: str, args: Args) -> Outcome:
    """
    A line that starts with the postscript marker.

    :param str answer: The answer.
    :param Args args: Holds `postscript_marker`.
    :returns: The outcome.
    :rtype: Outcome
    """
    marker = _str(args, "postscript_marker").strip()
    if marker == "P.P.S":
        pattern = r"\s*p\.\s?p\.\s?s.*$"
    elif marker == "P.S.":
        pattern = r"\s*p\.\s?s\..*$"
    else:
        pattern = r"\s*" + re.escape(marker.lower()) + r".*$"
    found = re.search(pattern, answer.lower(), flags=re.MULTILINE)
    return found is not None, "a postscript is needed"


def _check_constrained(answer: str) -> Outcome:
    """
    The answer contains one of the three fixed answers.

    :param str answer: The answer.
    :returns: The outcome.
    :rtype: Outcome
    """
    text = answer.strip()
    found = any(option in text for option in CONSTRAINED_OPTIONS)
    return found, "one of the fixed answers is needed"


def _check_words(answer: str, args: Args) -> Outcome:
    """
    The word count (runs of word characters) meets a relation.

    :param str answer: The answer.
    :param Args args: Holds `num_words` and `relation`.
    :returns: The outcome.
    :rtype: Outcome
    """
    count = len(re.findall(r"\w+", answer))
    return _compare(
        count, _str(args, "relation"), _int(args, "num_words"), "words"
    )


def _plain(check: Callable[[str], Outcome]) -> Checker:
    """
    Adapt a checker that takes no arguments to the `Checker` shape.

    :param Callable[[str], Outcome] check: The checker.
    :returns: A checker that ignores the arguments.
    :rtype: Checker
    """

    def run(answer: str, _args: Args) -> Outcome:
        """
        Run the wrapped checker.

        :param str answer: The answer.
        :param Args _args: Ignored.
        :returns: The outcome.
        :rtype: Outcome
        """
        return check(answer)

    return run


# At the end of the file because the table names every checker above, and a
# module-level dict needs them defined first.
CHECKERS: dict[str, Checker] = {
    "punctuation:no_comma": _plain(_check_no_comma),
    "detectable_format:number_highlighted_sections": _check_highlights,
    "detectable_content:number_placeholders": _check_placeholders,
    "combination:repeat_prompt": _check_repeat_prompt,
    "detectable_format:title": _plain(_check_title),
    "detectable_format:number_bullet_lists": _check_bullets,
    "detectable_format:multiple_sections": _check_sections,
    "startend:quotation": _plain(_check_quotation),
    "keywords:existence": _check_existence,
    "keywords:frequency": _check_frequency,
    "keywords:forbidden_words": _check_forbidden,
    "keywords:letter_frequency": _check_letter,
    "detectable_format:json_format": _plain(_check_json),
    "length_constraints:number_paragraphs": _check_paragraphs,
    "length_constraints:nth_paragraph_first_word": _check_nth_first_word,
    "combination:two_responses": _plain(_check_two_responses),
    "startend:end_checker": _check_end,
    "detectable_content:postscript": _check_postscript,
    "detectable_format:constrained_response": _plain(_check_constrained),
    "length_constraints:number_words": _check_words,
}
CHECKED_IDS = frozenset(CHECKERS)
