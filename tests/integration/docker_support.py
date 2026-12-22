"""The docker call shared by the live tests.

The file is ordered functions only.
"""

import re
import subprocess


def docker(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    """
    Run the docker CLI and capture its text output.

    :param str args: The arguments after `docker`.
    :param int timeout: Seconds before the call is abandoned.
    :returns: The finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return subprocess.run(
        ("docker", *args),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def read_env_value(text: str, key: str) -> str | None:
    """
    Find a variable in `.env` text, without quotes or inline comment.

    :param str text: The file's text.
    :param str key: The variable name.
    :returns: The value of the first line that sets it, or `None`.
    :rtype: str | None
    """
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            return clean_env_value(value)
    return None


def clean_env_value(raw: str) -> str:
    """
    Drop an inline `# comment` and one pair of surrounding quotes.

    :param str raw: The text after the `=`.
    :returns: The bare value.
    :rtype: str
    """
    value = re.sub(r"\s+#.*$", "", raw).strip()
    quotes = ('"', "'")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in quotes:
        return value[1:-1]
    return value
