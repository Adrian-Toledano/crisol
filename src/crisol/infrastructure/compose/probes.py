"""The real HTTP probe and `.env` reader for the UI doctor checks.

The file is ordered constants, then functions.
"""

import re
from pathlib import Path

import httpx

PROBE_TIMEOUT_SECONDS = 2.0


def http_status(url: str, client: httpx.Client | None = None) -> int | None:
    """
    GET a URL and return the HTTP status.

    Proxy environment variables are ignored: the target is local.

    :param str url: The address to ask.
    :param httpx.Client | None client: The client to use. None builds one
        with a 2 s timeout. Tests pass a mock transport.
    :returns: The status code, or None on a refused connection, a timeout
        or any other transport error.
    :rtype: int | None
    """
    if client is not None:
        return get_status(client, url)
    with httpx.Client(
        timeout=PROBE_TIMEOUT_SECONDS, trust_env=False
    ) as own_client:
        return get_status(own_client, url)


def get_status(client: httpx.Client, url: str) -> int | None:
    """
    GET a URL with a client, following redirects.

    :param httpx.Client client: The client to use.
    :param str url: The address to ask.
    :returns: The status code, or None on any transport error.
    :rtype: int | None
    """
    try:
        return client.get(url, follow_redirects=True).status_code
    except httpx.HTTPError:
        return None


def read_env_file(path: Path) -> dict[str, str] | None:
    """
    Read the `NAME=value` lines of a Compose `.env` file.

    Blank lines, comments and lines without `=` are skipped. Like docker
    compose, `export NAME=value` is accepted, one pair of quotes around a
    value is removed, and ` # note` after an unquoted value is dropped.

    :param Path path: The file.
    :returns: The values, or None when the file cannot be read.
    :rtype: dict[str, str] | None
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    pairs = (line.partition("=") for line in text.splitlines())
    return {
        strip_export(name): clean_value(value)
        for name, separator, value in pairs
        if separator and not name.lstrip().startswith("#")
    }


def strip_export(name: str) -> str:
    """
    Remove the name's whitespace and a leading `export` word.

    :param str name: The text left of the `=`.
    :returns: The variable name.
    :rtype: str
    """
    words = name.split()
    if len(words) > 1 and words[0] == "export":
        return words[1]
    return name.strip()


def clean_value(raw: str) -> str:
    """
    Unquote a value, or cut its inline comment when it is unquoted.

    :param str raw: The text right of the `=`.
    :returns: The value.
    :rtype: str
    """
    value = raw.strip()
    quotes = ("'", '"')
    for quote in quotes:
        closing = value.find(quote, 1)
        if value.startswith(quote) and closing != -1:
            return value[1:closing]
    return re.split(r"\s#", value, maxsplit=1)[0].strip()
