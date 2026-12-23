"""Rules for the hub URL: https only, and where the token may go.

The rules live in the domain so every adapter can apply them; the settings
and the bootstrap reach them through `crisol.config.hub_url`.

The file is ordered constants, then functions.
"""

from urllib.parse import SplitResult, urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
HUGGING_FACE_HOST = "huggingface.co"


def require_https(url: str) -> str:
    """
    Check that a hub URL is https, or http to this machine.

    :param str url: The URL as written in the settings.
    :returns: The same URL.
    :rtype: str
    :raises ValueError: If the scheme is not https (http is allowed only
        for localhost, 127.0.0.1 and ::1), the URL has no host or its port
        is not a number.
    """
    parts = urlsplit(url)
    host = parts.hostname
    if host is None:
        raise ValueError(f"{url!r} has no host; use https://<host>")
    _require_valid_port(url, parts)
    if parts.scheme == "https":
        return url
    if parts.scheme == "http" and host in LOOPBACK_HOSTS:
        return url
    raise ValueError(
        f"{url!r} is not https; a token and a download must not travel "
        "in clear text (http is allowed only for localhost)"
    )


def _require_valid_port(url: str, parts: SplitResult) -> None:
    """
    Check that the port of a URL, when it has one, is a valid number.

    :param str url: The URL, for the message.
    :param SplitResult parts: The URL split into its parts.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: If the port is not a number from 0 to 65535.
    """
    try:
        _ = parts.port
    except ValueError:
        raise ValueError(f"{url!r} has an invalid port") from None


def is_hugging_face_url(url: str) -> bool:
    """
    Tell whether a URL is https on huggingface.co or one of its subdomains.

    :param str url: The hub URL.
    :returns: True when the Hugging Face token may be sent there; a URL
        with another scheme, or none, is never one.
    :rtype: bool
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    subdomain = f".{HUGGING_FACE_HOST}"
    on_hub = host == HUGGING_FACE_HOST or host.endswith(subdomain)
    return parts.scheme == "https" and on_hub


def is_loopback_url(url: str) -> bool:
    """
    Tell whether a URL points at this machine.

    :param str url: The URL.
    :returns: True for localhost, 127.0.0.1 and ::1.
    :rtype: bool
    """
    return urlsplit(url).hostname in LOOPBACK_HOSTS
