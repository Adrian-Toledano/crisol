"""Helpers shared by the CLI command tests.

The file is ordered constants, then functions.
"""

import re

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def plain(text: str) -> str:
    """
    Remove colour codes from terminal output.

    :param str text: Output that may hold escape codes.
    :returns: The text without them.
    :rtype: str
    """
    return ANSI_ESCAPE.sub("", text)
