"""Tests for the whole-number rule of decoded JSON and YAML values.

The file is ordered constants, then tests.
"""

import pytest

from crisol.infrastructure.whole_number import is_count


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, True),
        (7, True),
        (True, False),
        (False, False),
        (1.0, False),
        ("1", False),
        (None, False),
    ],
)
def test_only_an_int_that_is_not_a_bool_is_a_count(
    value: object, expected: bool
) -> None:
    """
    A bool is an int in Python but not a count; floats and text are not.

    :param object value: A decoded value.
    :param bool expected: Whether it is a count.
    :returns: None; a pass means `is_count` matches the expectation.
    :rtype: None
    """
    assert is_count(value) is expected
