"""Tests for the server URL helper shared by the editor renderers.

The file is ordered tests only.
"""

import pytest

from crisol.application.server_url import normalise_base_url


@pytest.mark.parametrize(
    "given",
    [
        "http://h:1",
        "http://h:1/",
        "http://h:1/v1",
        "http://h:1/v1/",
        "http://h:1//v1//",
        "http://h:1/v1///",
    ],
)
def test_the_url_ends_in_exactly_one_v1(given: str) -> None:
    """
    Any spelling of the root gives the root plus one `/v1`.

    :param str given: The configured URL.
    :returns: Nothing. Passes when the result is `http://h:1/v1`.
    :rtype: None
    """
    assert normalise_base_url(given) == "http://h:1/v1"


def test_a_path_before_v1_is_kept() -> None:
    """
    A reverse-proxy path stays in front of the single `/v1`.

    :returns: Nothing. Passes when the path is kept.
    :rtype: None
    """
    assert normalise_base_url("http://h/llm/v1") == "http://h/llm/v1"


@pytest.mark.parametrize(
    "given", ["http://x//v1", "http://x/v1/", "http://x/", "http://x"]
)
def test_slashes_around_v1_collapse_to_one_path(given: str) -> None:
    """
    Doubled or trailing slashes around `/v1` do not survive.

    :param str given: The configured URL.
    :returns: Nothing. Passes when the result is `http://x/v1`.
    :rtype: None
    """
    assert normalise_base_url(given) == "http://x/v1"
