"""The real HTTP probe and `.env` reader for the UI doctor checks.

The file is ordered constants, then functions.
"""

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
    http = client or httpx.Client(
        timeout=PROBE_TIMEOUT_SECONDS, trust_env=False
    )
    try:
        return http.get(url, follow_redirects=True).status_code
    except httpx.HTTPError:
        return None


def read_env_file(path: Path) -> dict[str, str] | None:
    """
    Read the `NAME=value` lines of a Compose `.env` file.

    Blank lines, comments and lines without `=` are skipped, and one pair
    of quotes around a value is removed.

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
        name.strip(): value.strip().strip("'\"")
        for name, separator, value in pairs
        if separator and not name.lstrip().startswith("#")
    }
