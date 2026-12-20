"""GSM8K: load the sample, build the prompt and check an answer.

The final answer is the number after the last `#### ` marker (the
reference rule of the dataset). If the model wrote no marker, the last
number in the text is used. Strict integers only: `18.0` counts as 18 and
`2.5` as no answer.

The file is ordered constants, then functions.
"""

import json
import re
from pathlib import Path

from crisol.domain.evals import EvalItem

SUITE = "gsm8k"
MARKER_PATTERN = re.compile(r"#### (\-?[0-9\.\,]+)")
NUMBER_PATTERN = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
INSTRUCTION = (
    "Think step by step. End your answer with a final line of the form "
    "`#### <number>`, where <number> is only the final numeric answer."
)


def load_gsm8k_items(path: Path) -> tuple[EvalItem, ...]:
    """
    Load the GSM8K problems of a JSONL file as eval items.

    :param Path path: A file with one JSON object per line holding `id`,
        `question` and `answer` (the worked solution ending in `#### N`).
    :returns: The items in file order.
    :rtype: tuple[EvalItem, ...]
    :raises ValueError: If a final answer is missing or not an integer, or a
        line is not valid JSON (`json.JSONDecodeError`).
    :raises KeyError: If a row lacks `id`, `question` or `answer`.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    return tuple(_item_from_row(row) for row in rows)


def prompt_for(question: str) -> str:
    """
    Build the user message for a question.

    :param str question: The problem text.
    :returns: The question and the instruction on the final line.
    :rtype: str
    """
    return f"{question}\n\n{INSTRUCTION}"


def extract_answer(text: str) -> int | None:
    """
    Read the final integer of an answer.

    :param str text: The model's answer.
    :returns: The number after the last `#### ` marker, else the last
        number in the text, else None. A decimal with no fraction is
        returned as an integer; any other decimal gives None.
    :rtype: int | None
    """
    return _read_answer(text)[0]


def check_gsm8k(item: EvalItem, answer: str) -> tuple[bool, str]:
    """
    Check an answer against the item's final number.

    :param EvalItem item: A gsm8k item.
    :param str answer: The model's answer.
    :returns: Whether it passed and a short one-line detail.
    :rtype: tuple[bool, str]
    """
    value, source = _read_answer(answer)
    if value is None:
        return False, f"no number found, expected {item.final_number}"
    if value == item.final_number:
        return True, f"{source}: {value}"
    return False, f"{source}: got {value}, expected {item.final_number}"


def _item_from_row(row: dict[str, str]) -> EvalItem:
    """
    Build one item from a source row.

    :param dict[str, str] row: The `id`, `question` and `answer` fields.
    :returns: The item.
    :rtype: EvalItem
    :raises ValueError: If the reference answer is not an integer.
    :raises KeyError: If the row lacks `id`, `question` or `answer`.
    """
    match = MARKER_PATTERN.search(row["answer"].splitlines()[-1])
    number = _to_int(match.group(1)) if match else None
    if number is None:
        raise ValueError(f"{row['id']}: final answer is not an integer")
    return EvalItem(
        row["id"],
        SUITE,
        prompt_for(row["question"]),
        final_number=number,
    )


def _read_answer(text: str) -> tuple[int | None, str]:
    """
    Find the final number and say where it came from.

    :param str text: The model's answer.
    :returns: The number (or None) and `marker` or `last number`.
    :rtype: tuple[int | None, str]
    """
    markers = MARKER_PATTERN.findall(text)
    if markers:
        return _to_int(markers[-1]), "marker"
    numbers = NUMBER_PATTERN.findall(text)
    if numbers:
        return _to_int(numbers[-1]), "last number"
    return None, "last number"


def _to_int(raw: str) -> int | None:
    """
    Turn number text into an integer.

    :param str raw: Text such as `1,234`, `-5` or `18.0`.
    :returns: The integer, or None if it is not a whole number.
    :rtype: int | None
    """
    text = raw.replace(",", "").rstrip(".")
    try:
        number = float(text)
    except ValueError:
        return None
    if number != int(number):
        return None
    return int(number)
