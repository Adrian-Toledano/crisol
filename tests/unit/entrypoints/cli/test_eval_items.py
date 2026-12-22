"""Tests for the eval item reader of `crisol bench eval`.

The file is ordered functions, then tests.
"""

import json
from pathlib import Path

import pytest

from crisol.application.evals.suites import SuiteSource
from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError
from crisol.domain.evals import EvalItem
from crisol.entrypoints.cli.common import SuiteChoice
from crisol.entrypoints.cli.eval_items import load_items, read_suite


def load_with_missing_key(_path: Path) -> tuple[EvalItem, ...]:
    """
    Stand in for a loader that meets a record without a required key.

    :param Path _path: The items file (unused).
    :returns: Never.
    :rtype: tuple[EvalItem, ...]
    :raises KeyError: Always.
    """
    raise KeyError("prompt")


def write_gsm8k(tmp_path: Path, count: int) -> Settings:
    """
    Write a gsm8k problems file beside a bench prompts path.

    :param Path tmp_path: An empty directory.
    :param int count: How many problems to write.
    :returns: Settings whose `bench_prompts` sits in `tmp_path`.
    :rtype: Settings
    """
    folder = tmp_path / "gsm8k"
    folder.mkdir()
    rows = [
        json.dumps({"id": f"g-{n}", "question": "q", "answer": f"#### {n}"})
        for n in range(count)
    ]
    (folder / "problems.jsonl").write_text("\n".join(rows) + "\n")
    return Settings(bench_prompts=tmp_path / "prompts.jsonl")


def test_a_record_with_a_missing_key_is_a_config_error_naming_the_file(
    tmp_path: Path,
) -> None:
    """
    A loader that raises KeyError becomes a ConfigError with the path.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when ConfigError is raised, its text starts
        with the file path and names the missing key, and the cause is
        the KeyError.
    :rtype: None
    """
    path = tmp_path / "items.jsonl"
    source = SuiteSource("suite", "items.jsonl", load_with_missing_key)
    with pytest.raises(ConfigError) as caught:
        read_suite(source, path)
    assert str(caught.value).startswith(f"{path}: ")
    assert "prompt" in str(caught.value)
    assert isinstance(caught.value.__cause__, KeyError)


def test_load_items_cuts_each_suite_to_the_limit(tmp_path: Path) -> None:
    """
    A limit keeps only the first items of the suite, in file order.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when limit 2 of 4 gives the first two ids
        and no limit gives all four.
    :rtype: None
    """
    settings = write_gsm8k(tmp_path, 4)
    suites = [SuiteChoice.GSM8K]
    limited = load_items(settings, suites, 2)
    assert [item.item_id for item in limited] == ["g-0", "g-1"]
    assert len(load_items(settings, suites, None)) == 4
