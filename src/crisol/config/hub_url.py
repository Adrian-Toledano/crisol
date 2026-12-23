"""Rules for the hub URL: https only, and where the token may go.

The file is ordered constants, then functions.
"""

from urllib.parse import urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
HUGGING_FACE_HOST = "huggingface.co"


def require_https(url: str) -> str:
    """
    Check that a hub URL is https, or http to this machine.

    :param str url: The URL as written in the settings.
    :returns: The same URL.
    :rtype: str
    :raises ValueError: If the scheme is not https (http is allowed only
        for localhost, 127.0.0.1 and ::1) or the URL has no host.
    """
    parts = urlsplit(url)
    host = parts.hostname
    if host is None:
        raise ValueError(f"{url!r} has no host; use https://<host>")
    if parts.scheme == "https":
        return url
    if parts.scheme == "http" and host in LOOPBACK_HOSTS:
        return url
    raise ValueError(
        f"{url!r} is not https; a token and a download must not travel "
        "in clear text (http is allowed only for localhost)"
    )


def is_hugging_face_url(url: str) -> bool:
    """
    Tell whether a URL points at huggingface.co or one of its subdomains.

    :param str url: The hub URL.
    :returns: True when the Hugging Face token may be sent there.
    :rtype: bool
    """
    host = urlsplit(url).hostname or ""
    return host == HUGGING_FACE_HOST or host.endswith(f".{HUGGING_FACE_HOST}")
