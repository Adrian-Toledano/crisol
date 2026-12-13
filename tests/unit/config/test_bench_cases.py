"""Tests for loading the bench prompts from YAML.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.config.bench_cases import load_bench_cases
from crisol.config.settings import ConfigError
from crisol.domain.bench import BenchCase

REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_PROMPTS = REPO_ROOT / "config" / "bench" / "prompts.yaml"


def write(tmp_path: Path, text: str) -> Path:
    """
    Write `text` as the prompts file.

    :param Path tmp_path: An existing directory.
    :param str text: The YAML content.
    :returns: The file.
    :rtype: Path
    """
    path = tmp_path / "prompts.yaml"
    path.write_text(text)
    return path


def test_cases_are_loaded_in_file_order(tmp_path: Path) -> None:
    """
    Each entry becomes a BenchCase, in the order written.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the list equals the expected cases.
    :rtype: None
    """
    text = (
        "cases:\n"
        "  - {name: a, prompt: one, max_tokens: 5}\n"
        "  - {name: b, prompt: two, max_tokens: 6}\n"
    )
    assert load_bench_cases(write(tmp_path, text)) == [
        BenchCase("a", "one", 5),
        BenchCase("b", "two", 6),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "cases: []\n",
        "cases: 3\n",
        "- a\n",
        "cases:\n  - x\n",
        "cases:\n  - {name: a, prompt: p}\n",
        "cases:\n  - {name: a, prompt: p, max_tokens: '5'}\n",
        "cases:\n  - {name: a, prompt: p, max_tokens: 0}\n",
        "cases:\n  - {name: 3, prompt: p, max_tokens: 5}\n",
        "cases:\n  - {name: a, prompt: p, max_tokens: 5}\n"
        "  - {name: a, prompt: q, max_tokens: 5}\n",
        "cases: [unclosed\n",
    ],
)
def test_invalid_files_raise_a_config_error(tmp_path: Path, text: str) -> None:
    """
    Missing, empty, mistyped or duplicated cases are a ConfigError that
    names the file.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :param str text: The YAML to try, from the parametrize table.
    :returns: Nothing. Passes when ConfigError mentions the file name.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=r"prompts\.yaml"):
        load_bench_cases(write(tmp_path, text))


def test_a_missing_file_is_a_config_error(tmp_path: Path) -> None:
    """
    A file that does not exist is reported, not a raw OSError.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the path.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=r"nope\.yaml"):
        load_bench_cases(tmp_path / "nope.yaml")


def test_the_repo_prompts_file_has_a_short_and_a_long_case() -> None:
    """
    The shipped prompts load, have unique names, and the long prompt is
    longer than the short one.

    :returns: Nothing. Passes when both properties hold.
    :rtype: None
    """
    cases = {case.name: case for case in load_bench_cases(REPO_PROMPTS)}
    assert {"short", "long"} <= set(cases)
    assert len(cases["long"].prompt) > 10 * len(cases["short"].prompt)
