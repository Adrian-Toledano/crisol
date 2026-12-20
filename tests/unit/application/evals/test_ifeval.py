"""Data-integrity tests for the shipped IFEval subset."""

import json
from pathlib import Path

import pytest

from crisol.application.evals.ifeval import load_ifeval_items
from crisol.domain.evals import EvalItem

IFEVAL_DIR = (
    Path(__file__).resolve().parents[4] / "config" / "bench" / "ifeval"
)
PROMPTS = IFEVAL_DIR / "prompts.jsonl"

EASY_IDS = frozenset(
    {
        "punctuation:no_comma",
        "detectable_format:number_highlighted_sections",
        "detectable_content:number_placeholders",
        "combination:repeat_prompt",
        "detectable_format:title",
        "detectable_format:number_bullet_lists",
        "detectable_format:multiple_sections",
        "startend:quotation",
        "keywords:existence",
        "keywords:frequency",
        "keywords:forbidden_words",
        "keywords:letter_frequency",
        "detectable_format:json_format",
        "length_constraints:number_paragraphs",
        "length_constraints:nth_paragraph_first_word",
        "combination:two_responses",
        "startend:end_checker",
        "detectable_content:postscript",
        "detectable_format:constrained_response",
        "length_constraints:number_words",
    }
)


@pytest.fixture(scope="module")
def items() -> tuple[EvalItem, ...]:
    """
    Load the shipped subset once.

    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    """
    return load_ifeval_items(PROMPTS)


def test_subset_has_between_60_and_100_items(
    items: tuple[EvalItem, ...],
) -> None:
    """
    The shipped subset has a usable size.

    :param tuple[EvalItem, ...] items: The loaded items.
    :returns: None; a pass means 60 to 100 items were loaded.
    :rtype: None
    """
    assert 60 <= len(items) <= 100


def test_every_item_is_an_ifeval_item_with_instructions(
    items: tuple[EvalItem, ...],
) -> None:
    """
    Items are IFEval items, each with at least one instruction.

    :param tuple[EvalItem, ...] items: The loaded items.
    :returns: None; a pass means the suite and instructions are set.
    :rtype: None
    """
    assert all(item.suite == "ifeval" for item in items)
    assert all(item.instructions for item in items)


def test_every_instruction_id_is_in_the_easy_list(
    items: tuple[EvalItem, ...],
) -> None:
    """
    No item uses an instruction outside the easy list.

    :param tuple[EvalItem, ...] items: The loaded items.
    :returns: None; a pass means all ids are easy ids.
    :rtype: None
    """
    used = {
        instruction.instruction_id
        for item in items
        for instruction in item.instructions
    }
    assert used <= EASY_IDS


def test_item_ids_are_unique(items: tuple[EvalItem, ...]) -> None:
    """
    Item ids do not repeat.

    :param tuple[EvalItem, ...] items: The loaded items.
    :returns: None; a pass means no duplicate id.
    :rtype: None
    """
    ids = [item.item_id for item in items]
    assert len(ids) == len(set(ids))


def test_kwargs_are_kept_as_name_value_pairs(
    items: tuple[EvalItem, ...],
) -> None:
    """
    A list argument becomes a tuple, so items stay hashable.

    :param tuple[EvalItem, ...] items: The loaded items.
    :returns: None; a pass means every item hashes.
    :rtype: None
    """
    assert len({hash(item) for item in items}) > 1


def test_attribution_and_license_files_exist() -> None:
    """
    The attribution and the Apache license text ship with the data.

    :returns: None; a pass means both files exist and name the source.
    :rtype: None
    """
    attribution = (IFEVAL_DIR / "ATTRIBUTION.md").read_text()
    license_text = (IFEVAL_DIR / "LICENSE-Apache-2.0.txt").read_text()
    assert "Copyright The Google Research Authors" in attribution
    assert "2311.07911" in attribution
    assert "Apache License" in license_text


def write_line(tmp_path: Path, **changes: object) -> Path:
    """
    Write one JSONL line of an IFEval prompt, with some fields replaced.

    :param Path tmp_path: A fresh directory.
    :param object changes: Fields to override.
    :returns: The file.
    :rtype: Path
    """
    row: dict[str, object] = {
        "key": 7,
        "prompt": "Say hi.",
        "instruction_id_list": ["punctuation:no_comma"],
        "kwargs": [{}],
    }
    row.update(changes)
    path = tmp_path / "p.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return path


def test_ids_and_kwargs_of_different_size_are_refused(tmp_path: Path) -> None:
    """
    A line whose lists differ in size is an error naming its key.

    :param Path tmp_path: A fresh directory.
    :returns: None; a pass means a ValueError with the key and the reason.
    :rtype: None
    """
    path = write_line(tmp_path, kwargs=[{}, {}])
    with pytest.raises(ValueError, match="key 7: ids and kwargs differ"):
        load_ifeval_items(path)


def test_null_arguments_load_and_other_objects_are_refused(
    tmp_path: Path,
) -> None:
    """
    A `null` argument is kept as None; an object is not a supported value.

    :param Path tmp_path: A fresh directory.
    :returns: None; a pass means None is loaded and a dict raises.
    :rtype: None
    """
    path = write_line(tmp_path, kwargs=[{"letter": None, "list": [1, "a"]}])
    kwargs = load_ifeval_items(path)[0].instructions[0].kwargs
    assert kwargs == (("letter", None), ("list", (1, "a")))
    bad = write_line(tmp_path, kwargs=[{"x": {"a": 1}}])
    with pytest.raises(ValueError, match="unsupported argument value"):
        load_ifeval_items(bad)
