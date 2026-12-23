"""Tests for `is_loopback_url` on URLs that have no host.

The file is ordered tests only.
"""

import pytest

from crisol.domain.hub_url import is_loopback_url


@pytest.mark.parametrize("url", ["file:///x", "", "http:///x", "/models"])
def test_a_url_without_a_host_is_not_loopback(url: str) -> None:
    """
    No host means no machine, so the loopback exemption never applies.

    :param str url: A URL with no host part.
    :returns: None; a pass means the answer is False.
    :rtype: None
    """
    assert is_loopback_url(url) is False


@pytest.mark.parametrize(
    "url",
    ["http://localhost/x", "http://127.0.0.1:8/x", "http://[::1]:8/x"],
)
def test_a_url_on_this_machine_is_loopback(url: str) -> None:
    """
    The three loopback names are recognised, with or without a port.

    :param str url: A loopback URL.
    :returns: None; a pass means the answer is True.
    :rtype: None
    """
    assert is_loopback_url(url) is True
