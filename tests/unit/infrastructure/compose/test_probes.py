"""Tests for the real HTTP status probe and the `.env` reader.

The probe runs on an httpx mock transport; no network is used.

The file is ordered functions, then tests.
"""

from pathlib import Path

import httpx

from crisol.infrastructure.compose.probes import http_status, read_env_file


def client_for(handler: httpx.MockTransport) -> httpx.Client:
    """
    Build a client over a mock transport.

    :param httpx.MockTransport handler: The fake server.
    :returns: The client.
    :rtype: httpx.Client
    """
    return httpx.Client(transport=handler)


def test_status_is_returned_for_any_answer() -> None:
    """
    The probe returns the status code, also for a 5xx.

    :returns: Nothing. Passes when 200 and 503 come back as given.
    :rtype: None
    """
    for code in (200, 503):
        transport = httpx.MockTransport(lambda _r, c=code: httpx.Response(c))
        assert http_status("http://x", client_for(transport)) == code


def test_connection_error_and_timeout_are_none() -> None:
    """
    A refused connection and a timeout both give None, not an exception.

    :returns: Nothing. Passes when both cases return None.
    :rtype: None
    """

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def hang(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    for handler in (refuse, hang):
        client = client_for(httpx.MockTransport(handler))
        assert http_status("http://x", client) is None


def test_env_file_is_parsed_into_values(tmp_path: Path) -> None:
    """
    Comments, blank lines and surrounding quotes are handled.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when only the assignments are returned.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_text(
        "# note\n\nA=1\nB = \"two\"\nC='3'\nD=\nnot an assignment\n"
    )
    assert read_env_file(path) == {"A": "1", "B": "two", "C": "3", "D": ""}


def test_missing_or_unreadable_env_file_is_none(tmp_path: Path) -> None:
    """
    A missing file and a directory both give None.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when both return None.
    :rtype: None
    """
    assert read_env_file(tmp_path / ".env") is None
    assert read_env_file(tmp_path) is None
