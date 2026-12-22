"""The `.env` reader of the live tests understands quotes and comments.

The file is ordered constants, then tests.
"""

import pytest

from tests.integration.docker_support import read_env_value

CASES = (
    ("TAG=v1", "v1"),
    ("TAG = v1 ", "v1"),
    ('TAG="v1"', "v1"),
    ("TAG='v1'", "v1"),
    ("TAG=v1 # pinned", "v1"),
    ('TAG="v1"  # pinned', "v1"),
)


@pytest.mark.parametrize(("line", "expected"), CASES)
def test_value_has_no_quotes_or_inline_comment(
    line: str, expected: str
) -> None:
    """
    The value is returned bare.

    :param str line: One `.env` line.
    :param str expected: The value it holds.
    :returns: Nothing. Passes when quotes, spaces and an inline comment
        are gone.
    :rtype: None
    """
    assert read_env_value(line, "TAG") == expected


def test_missing_key_gives_none() -> None:
    """
    A key that is absent, or only in a comment line, is not found.

    :returns: Nothing. Passes when the result is `None`.
    :rtype: None
    """
    text = "# TAG=v1\nOTHER=v2\n"
    assert read_env_value(text, "TAG") is None


def test_first_matching_line_wins() -> None:
    """
    The first line that names the key gives the value.

    :returns: Nothing. Passes when the first value is returned.
    :rtype: None
    """
    assert read_env_value("TAG=a\nTAG=b\n", "TAG") == "a"
