"""Tests for the hub URL rules: who gets the token, what is accepted.

The file is ordered constants, then tests.
"""

import re

import pytest

from crisol.config.hub_url import is_hugging_face_url, require_https

HOST_CASES = [
    ("https://huggingface.co:443/x", True),
    ("https://user:pw@huggingface.co", True),  # pragma: allowlist secret
    ("https://huggingface.co@evil.com", False),
    ("https://HUGGINGFACE.CO", True),
    ("https://hub.huggingface.co", True),
    ("https://evil.com/huggingface.co", False),
    ("https://huggingface.co.evil.com", False),
    ("https://nothuggingface.co", False),
    ("http://huggingface.co", False),
    ("huggingface.co", False),
    ("//huggingface.co", False),
]
REFUSED_HTTP = [
    "http://0.0.0.0",
    "http://localhost.evil.com",
    "http://127.0.0.1.evil.com",
    "http://huggingface.co",
]
ACCEPTED_HTTP = ["http://[::1]", "http://localhost", "http://127.0.0.1:8000"]
BAD_PORTS = [
    "https://huggingface.co:bad",
    "http://localhost:x",
    "https://hf.test:99999",
]


@pytest.mark.parametrize(("url", "expected"), HOST_CASES)
def test_the_token_goes_only_to_the_hugging_face_host(
    url: str, expected: bool
) -> None:
    """
    The host decides, not the userinfo, the path or a look-alike suffix.

    :param str url: The hub URL.
    :param bool expected: Whether the Hugging Face token may go there.
    :returns: None; a pass means the answer equals `expected`.
    :rtype: None
    """
    assert is_hugging_face_url(url) is expected


@pytest.mark.parametrize("url", REFUSED_HTTP)
def test_http_is_refused_for_any_host_but_this_machine(url: str) -> None:
    """
    Plain http is allowed to the loopback names only.

    :param str url: An http URL.
    :returns: None; a pass means ValueError naming https.
    :rtype: None
    """
    with pytest.raises(ValueError, match="https"):
        require_https(url)


@pytest.mark.parametrize("url", ACCEPTED_HTTP)
def test_http_is_accepted_to_this_machine(url: str) -> None:
    """
    Loopback http is a valid hub URL, written as given.

    :param str url: A loopback URL.
    :returns: None; a pass means the same text comes back.
    :rtype: None
    """
    assert require_https(url) == url


@pytest.mark.parametrize("url", BAD_PORTS)
def test_a_port_that_is_not_a_number_is_refused(url: str) -> None:
    """
    A bad port is a clear error here, never a raw httpx one later.

    :param str url: A URL with an invalid port.
    :returns: None; a pass means ValueError naming the port.
    :rtype: None
    """
    with pytest.raises(ValueError, match="port"):
        require_https(url)


def test_the_refusal_of_clear_text_says_why_in_full() -> None:
    """
    The message names the URL, the risk and the one exception.

    :returns: None; a pass means the whole text is as written.
    :rtype: None
    """
    expected = (
        "'http://example.com' is not https; a token and a download must "
        "not travel in clear text (http is allowed only for localhost)"
    )
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        require_https("http://example.com")


def test_a_bad_port_is_named_with_its_url() -> None:
    """
    The invalid-port message carries the URL as written.

    :returns: None; a pass means the whole text is as written.
    :rtype: None
    """
    expected = "'https://hf.test:99999' has an invalid port"
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        require_https("https://hf.test:99999")


def test_a_url_without_a_host_is_named_in_full() -> None:
    """
    The no-host message carries the URL and the form to use.

    :returns: None; a pass means the whole text is as written.
    :rtype: None
    """
    expected = "'https://' has no host; use https://<host>"
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        require_https("https://")
