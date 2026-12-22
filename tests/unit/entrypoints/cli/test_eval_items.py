"""Tests for the eval item reader of `crisol bench eval`.

The file is ordered functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.evals.suites import SuiteSource
from crisol.domain.errors import ConfigError
from crisol.domain.evals import EvalItem
from crisol.entrypoints.cli.eval_items import read_suite


def load_with_missing_key(_path: Path) -> tuple[EvalItem, ...]:
    """
    Stand in for a loader that meets a record without a required key.

    :param Path _path: The items file (unused).
    :returns: Never.
    :rtype: tuple[EvalItem, ...]
    :raises KeyError: Always.
    """
    raise KeyError("prompt")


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
