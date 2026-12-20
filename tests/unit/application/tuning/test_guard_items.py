"""Tests for the eval items of the quality guard.

The items are the public ones shipped in `config/bench`.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.tuning.guard_items import load_guard_items
from crisol.application.tuning.tools import TuneError

BENCH = Path(__file__).parents[4] / "config" / "bench"


def test_the_first_items_of_a_suite_are_taken() -> None:
    """
    Cut a suite to the first N items, in file order.

    :returns: None. A pass means 5 items of the asked suite.
    :rtype: None
    """
    items = load_guard_items(BENCH, "ifeval", 5)
    assert len(items) == 5
    assert {item.suite for item in items} == {"ifeval"}


def test_the_same_call_gives_the_same_items() -> None:
    """
    Give both entries of the guard the same items.

    :returns: None. A pass means two calls agree.
    :rtype: None
    """
    first = load_guard_items(BENCH, "gsm8k", 3)
    assert first == load_guard_items(BENCH, "gsm8k", 3)


def test_an_unknown_suite_is_a_tune_error() -> None:
    """
    Refuse a suite name that does not exist.

    :returns: None. A pass means the message names the suites.
    :rtype: None
    """
    with pytest.raises(TuneError) as caught:
        load_guard_items(BENCH, "nope", 5)
    assert str(caught.value) == (
        "unknown eval suite 'nope': use one of ifeval, gsm8k, bfcl"
    )


def test_a_missing_folder_is_a_tune_error(tmp_path: Path) -> None:
    """
    Turn a missing items file into a message that names the file.

    :param Path tmp_path: An empty folder.
    :returns: None. A pass means a TuneError names the path.
    :rtype: None
    """
    with pytest.raises(TuneError, match=r"prompts\.jsonl"):
        load_guard_items(tmp_path, "ifeval", 5)


def test_the_bfcl_suite_loads_its_own_file() -> None:
    """
    Read the tool-calling suite from its own folder and file.

    :returns: None. A pass means 3 items of the `bfcl` suite.
    :rtype: None
    """
    items = load_guard_items(BENCH, "bfcl", 3)
    assert len(items) == 3
    assert {item.suite for item in items} == {"bfcl"}


def test_a_malformed_file_is_a_tune_error(tmp_path: Path) -> None:
    """
    Turn an item file that is not valid into a message naming it.

    :param Path tmp_path: A folder with a broken file.
    :returns: None. A pass means a TuneError names the file.
    :rtype: None
    """
    folder = tmp_path / "ifeval"
    folder.mkdir()
    (folder / "prompts.jsonl").write_text("{not json\n", encoding="utf-8")
    with pytest.raises(TuneError, match=r"cannot read .*prompts\.jsonl"):
        load_guard_items(tmp_path, "ifeval", 5)
