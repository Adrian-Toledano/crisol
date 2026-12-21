"""Helper shared by the tests of domain error messages.

The file is ordered types, then functions.
"""

from collections.abc import Callable

import pytest

type Build = Callable[[], object]


def message_of(build: Build) -> str:
    """
    Build an object that must be refused and return the message.

    :param Build build: Builds the invalid object.
    :returns: The text of the ValueError.
    :rtype: str
    """
    with pytest.raises(ValueError, match=r".") as caught:
        build()
    return str(caught.value)
