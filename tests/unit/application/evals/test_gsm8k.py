"""Tests for the GSM8K sample, the prompt and the answer check.

The file is ordered constants, then tests. The strings are hand-written
fixtures, never model output.
"""

import json
from pathlib import Path

import pytest

from crisol.application.evals.gsm8k import (
    check_gsm8k,
    load_gsm8k_items,
    prompt_for,
)
from crisol.domain.evals import EvalItem

GSM8K_DIR = Path(__file__).resolve().parents[4] / "config" / "bench" / "gsm8k"
PROBLEMS = GSM8K_DIR / "problems.jsonl"
EXPECTED_ITEMS = 50
ITEM = EvalItem("gsm8k-0", "gsm8k", "q", final_number=18)


def test_shipped_files_exist() -> None:
    """
    Check the sample and its license files are shipped.

    :returns: None. A pass means the three files exist.
    :rtype: None
    """
    for name in ("problems.jsonl", "ATTRIBUTION.md", "LICENSE-MIT.txt"):
        assert (GSM8K_DIR / name).is_file()


def test_license_and_attribution_keep_the_notice() -> None:
    """
    Check the MIT notice and the citation are kept.

    :returns: None. A pass means both texts carry the required lines.
    :rtype: None
    """
    license_text = (GSM8K_DIR / "LICENSE-MIT.txt").read_text()
    attribution = (GSM8K_DIR / "ATTRIBUTION.md").read_text()
    assert "Copyright (c) 2021 OpenAI" in license_text
    assert "Copyright (c) 2021 OpenAI" in attribution
    assert "2110.14168" in attribution
    assert "Permission is hereby granted" in attribution


def test_sample_loads_fifty_unique_items() -> None:
    """
    Check the shipped sample has 50 unique gsm8k items.

    :returns: None. A pass means 50 ids, all distinct, suite gsm8k.
    :rtype: None
    """
    items = load_gsm8k_items(PROBLEMS)
    assert len(items) == EXPECTED_ITEMS
    assert len({item.item_id for item in items}) == EXPECTED_ITEMS
    assert {item.suite for item in items} == {"gsm8k"}


def test_sample_final_numbers_match_source_lines() -> None:
    """
    Check each item's number is the one on its `####` line.

    :returns: None. A pass means every number equals the source marker.
    :rtype: None
    """
    rows = [json.loads(x) for x in PROBLEMS.read_text().splitlines()]
    items = load_gsm8k_items(PROBLEMS)
    for row, item in zip(rows, items, strict=True):
        last = row["answer"].splitlines()[-1]
        assert last.startswith("#### ")
        assert item.final_number == int(last[5:].replace(",", ""))


def test_loader_removes_commas_and_prompt_uses_question(
    tmp_path: Path,
) -> None:
    """
    Check commas are removed and the prompt holds the question.

    :param Path tmp_path: A fresh directory.
    :returns: None. A pass means 1,234 loads as 1234.
    :rtype: None
    """
    path = tmp_path / "p.jsonl"
    row = {"id": "a", "question": "How many?", "answer": "x\n#### 1,234"}
    path.write_text(json.dumps(row) + "\n")
    (item,) = load_gsm8k_items(path)
    assert item.final_number == 1234
    assert item.prompt == prompt_for("How many?")


def test_loader_rejects_a_non_integer_answer(tmp_path: Path) -> None:
    """
    Check a non-integer reference answer is refused.

    :param Path tmp_path: A fresh directory.
    :returns: None. A pass means a ValueError is raised.
    :rtype: None
    """
    path = tmp_path / "p.jsonl"
    row = {"id": "a", "question": "q", "answer": "x\n#### 2.5"}
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="integer"):
        load_gsm8k_items(path)


def test_prompt_has_question_and_marker_instruction() -> None:
    """
    Check the prompt holds the question and the marker instruction.

    :returns: None. A pass means both are present, question first.
    :rtype: None
    """
    prompt = prompt_for("How many apples?")
    assert prompt.startswith("How many apples?")
    assert "#### <number>" in prompt


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("so it is 5.\n#### 42", 42),
        ("#### 1,234", 1234),
        ("#### 3 then later #### 7", 7),
        ("I get 10 and then 12 apples", 12),
        ("#### -5", -5),
        ("no marker, answer -8", -8),
        ("#### 18.0", 18),
        ("#### 18..", 18),
        ("the total is 1,000 dollars", 1000),
        ("#### 7 and then 9", 7),
        ("no digits here", None),
        ("", None),
    ],
)
def test_extract_answer(text: str, expected: int | None) -> None:
    """
    Check the answer is read from the marker or the last number.

    :param str text: A hand-written answer.
    :param expected: The number expected, or None.
    :returns: None. A pass means the item with that final number passes,
        and a text with no number fails with the "no number" detail.
    :rtype: None
    """
    item = EvalItem("gsm8k-0", "gsm8k", "q", final_number=expected or 0)
    passed, detail = check_gsm8k(item, text)
    if expected is None:
        assert not passed
        assert detail.startswith("no number found")
    else:
        assert passed


def test_extract_answer_non_integer_is_not_equal() -> None:
    """
    Check a decimal that is not whole does not become an integer.

    :returns: None. A pass means 2.5 is not read as 2 or 3.
    :rtype: None
    """
    for final in (2, 3):
        item = EvalItem("gsm8k-0", "gsm8k", "q", final_number=final)
        assert not check_gsm8k(item, "#### 2.5")[0]


def test_check_passes_on_marker() -> None:
    """
    Check a right marker answer passes and says how it was read.

    :returns: None. A pass means passed with detail `marker`.
    :rtype: None
    """
    passed, detail = check_gsm8k(ITEM, "work\n#### 18")
    assert passed
    assert "marker" in detail


def test_check_passes_on_last_number() -> None:
    """
    Check a right answer without marker passes through the fallback.

    :returns: None. A pass means passed with detail `last number`.
    :rtype: None
    """
    passed, detail = check_gsm8k(ITEM, "it makes 18")
    assert passed
    assert "last number" in detail


def test_check_fails_with_expected_value() -> None:
    """
    Check a wrong answer fails and the detail names the expected value.

    :returns: None. A pass means failed, one short line with 18.
    :rtype: None
    """
    passed, detail = check_gsm8k(ITEM, "#### 17")
    assert not passed
    assert "18" in detail
    assert "\n" not in detail


def test_check_fails_when_no_number() -> None:
    """
    Check an answer with no number fails.

    :returns: None. A pass means failed, detail says no number.
    :rtype: None
    """
    passed, detail = check_gsm8k(ITEM, "I do not know")
    assert not passed
    assert "no number" in detail


def test_every_detail_is_exact() -> None:
    """
    Check the one-line reasons word for word, for each way to be read.

    :returns: None. A pass means the five details are as written.
    :rtype: None
    """
    assert check_gsm8k(ITEM, "#### 18") == (True, "marker: 18")
    assert check_gsm8k(ITEM, "so 18") == (True, "last number: 18")
    assert check_gsm8k(ITEM, "#### 17") == (
        False,
        "marker: got 17, expected 18",
    )
    assert check_gsm8k(ITEM, "so 5") == (
        False,
        "last number: got 5, expected 18",
    )
    assert check_gsm8k(ITEM, "none") == (
        False,
        "no number found, expected 18",
    )


def test_loader_rejects_an_answer_without_a_marker(tmp_path: Path) -> None:
    """
    Check a reference solution with no `####` line is a ValueError that
    names the problem, not an attribute error.

    :param Path tmp_path: A fresh directory.
    :returns: None. A pass means a ValueError naming the id.
    :rtype: None
    """
    path = tmp_path / "p.jsonl"
    row = {"id": "gsm8k-9", "question": "q", "answer": "no marker here"}
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="gsm8k-9: final answer"):
        load_gsm8k_items(path)


def test_a_single_trailing_dot_after_the_marker_number_is_dropped() -> None:
    """
    Check `#### 18.` (a full stop after the number) reads as 18.

    :returns: None. A pass means 18 is read.
    :rtype: None
    """
    assert check_gsm8k(ITEM, "so\n#### 18.")[0]


def test_a_negative_reference_answer_loads_as_a_negative_number(
    tmp_path: Path,
) -> None:
    """
    Check the loader keeps the minus sign of a reference answer.

    :param Path tmp_path: A fresh directory.
    :returns: None. A pass means -5 loads as -5.
    :rtype: None
    """
    path = tmp_path / "p.jsonl"
    row = {"id": "a", "question": "q", "answer": "x\n#### -5"}
    path.write_text(json.dumps(row) + "\n")
    (item,) = load_gsm8k_items(path)
    assert item.final_number == -5


def test_the_reference_answer_is_read_from_the_last_line_only(
    tmp_path: Path,
) -> None:
    """
    Check a marker on an earlier line is ignored by the loader: the last
    line decides, and with no marker there it is refused.

    :param Path tmp_path: A fresh directory.
    :returns: None. A pass means the earlier marker is not used.
    :rtype: None
    """
    path = tmp_path / "p.jsonl"
    row = {"id": "g-1", "question": "q", "answer": "#### 4\nso it is five"}
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="g-1: final answer"):
        load_gsm8k_items(path)
    row["answer"] = "#### 4\nthen\n#### 9"
    path.write_text(json.dumps(row) + "\n")
    assert load_gsm8k_items(path)[0].final_number == 9
