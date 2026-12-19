"""The server URL the editor configs point at.

Shared by the Continue and Copilot renderers. No I/O.

The file is ordered constants, then functions.
"""

API_SUFFIX = "/v1"


def normalise_base_url(base_url: str) -> str:
    """
    Give the URL exactly one `/v1` and no trailing slash.

    :param str base_url: The configured URL.
    :returns: For example "http://127.0.0.1:8080/v1".
    :rtype: str
    """
    root = base_url.rstrip("/").removesuffix(API_SUFFIX).rstrip("/")
    return f"{root}{API_SUFFIX}"
