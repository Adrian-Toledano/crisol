"""Tests for the real HTTP status probe and the `.env` reader.

The probe runs on an httpx mock transport; no network is used.

The file is ordered functions, then tests.
"""

from pathlib import Path

import httpx
import pytest

from crisol.infrastructure.compose.probes import http_status, read_env_file


def client_for(handler: httpx.MockTransport) -> httpx.Client:
    """
    Build a client over a mock transport.

    :param httpx.MockTransport handler: The fake server.
    :returns: The client.
    :rtype: httpx.Client
    """
    return httpx.Client(transport=handler)


def recorder_class(made: list[dict[str, object]], exits: list[bool]) -> type:
    """
    Build a stand-in for `httpx.Client` that records its use.

    :param list[dict[str, object]] made: Receives the constructor kwargs.
    :param list[bool] exits: Receives True on each exit of a with block.
    :returns: The class, answering 204 to every GET.
    :rtype: type
    """

    class Recorder:
        def __init__(self, **kwargs: object) -> None:
            made.append(kwargs)

        def __enter__(self) -> "Recorder":
            return self

        def __exit__(self, *_exc: object) -> None:
            exits.append(True)

        def get(self, _url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(204)

    return Recorder


@pytest.mark.parametrize("code", [200, 503])
def test_status_is_returned_for_any_answer(code: int) -> None:
    """
    The probe returns the status code, also for a 5xx.

    :param int code: The status the fake server answers.
    :returns: Nothing. Passes when the code comes back as given.
    :rtype: None
    """
    transport = httpx.MockTransport(lambda _r: httpx.Response(code))
    assert http_status("http://x", client_for(transport)) == code


def test_redirects_are_followed() -> None:
    """
    A 302 to another address gives the final status.

    :returns: Nothing. Passes when 302 then 200 returns 200.
    :rtype: None
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/end"})
        return httpx.Response(200)

    client = client_for(httpx.MockTransport(handler))
    assert http_status("http://x/start", client) == 200


def test_default_client_has_a_short_timeout_and_ignores_the_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With no client given, the one it builds has timeout 2.0 and no env.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the recorded client arguments are
        `timeout=2.0` and `trust_env=False`.
    :rtype: None
    """
    made: list[dict[str, object]] = []
    monkeypatch.setattr(httpx, "Client", recorder_class(made, []))
    assert http_status("http://x") == 204
    assert made == [{"timeout": 2.0, "trust_env": False}]


def test_own_client_is_closed_and_a_given_one_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The client the probe builds is closed; one passed in stays open.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the built client was exited once and
        the given client is not closed.
    :rtype: None
    """
    exits: list[bool] = []
    monkeypatch.setattr(httpx, "Client", recorder_class([], exits))
    http_status("http://x")
    assert exits == [True]
    monkeypatch.undo()
    given = client_for(httpx.MockTransport(lambda _r: httpx.Response(200)))
    http_status("http://x", given)
    assert not given.is_closed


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


def test_non_utf8_env_file_is_none(tmp_path: Path) -> None:
    """
    Bytes that are not UTF-8 give None, not an exception.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_bytes(b"A=\xff\xfe\n")
    assert read_env_file(path) is None


def test_non_ascii_value_round_trips(tmp_path: Path) -> None:
    """
    A UTF-8 value with non-ASCII characters is read back intact.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the value equals what was written.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_bytes("A=cañón\n".encode())
    assert read_env_file(path) == {"A": "cañón"}


@pytest.mark.parametrize("line", ["# X=1", "   # X=1", "#X=1"])
def test_comment_lines_produce_no_keys(tmp_path: Path, line: str) -> None:
    """
    A comment is skipped whatever its spacing.

    :param Path tmp_path: A scratch directory.
    :param str line: The comment line.
    :returns: Nothing. Passes when the result is exactly empty.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_text(f"{line}\n")
    assert read_env_file(path) == {}


def test_value_keeps_later_equals_signs(tmp_path: Path) -> None:
    """
    Only the first `=` splits the line.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when `A=b=c` gives "b=c".
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_text("A=b=c\n")
    assert read_env_file(path) == {"A": "b=c"}


def test_crlf_lines_leave_no_carriage_return(tmp_path: Path) -> None:
    """
    Windows line endings do not end up in the values.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the value has no trailing "\\r".
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_bytes(b"A=1\r\nB=2\r\n")
    assert read_env_file(path) == {"A": "1", "B": "2"}


def test_inline_comment_after_an_unquoted_value_is_dropped(
    tmp_path: Path,
) -> None:
    """
    ` # note` after an unquoted value is not part of it; `#` glued to the
    value or inside quotes is kept, like docker compose.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the exact dict is returned.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_text("A=1 # note\nB=1#x\nC=\"a # b\"\nD='c' # n\n")
    assert read_env_file(path) == {
        "A": "1",
        "B": "1#x",
        "C": "a # b",
        "D": "c",
    }


def test_export_prefix_is_accepted(tmp_path: Path) -> None:
    """
    `export NAME=value` gives NAME, while a name that merely starts with
    "export" is kept whole.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the exact dict is returned.
    :rtype: None
    """
    path = tmp_path / ".env"
    path.write_text("export A=1\nexport   B='2'\nexporter=3\n")
    assert read_env_file(path) == {"A": "1", "B": "2", "exporter": "3"}
