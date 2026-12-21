"""Tests for the terms of a two-level design.

The file is ordered constants, then tests.
"""

from crisol.application.tuning.effects import distinct_terms

FRACTION: list[tuple[float, ...]] = [
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (1.0, 1.0, 1.0),
]
OPPOSITE: list[tuple[float, ...]] = [(-1.0, 1.0), (1.0, -1.0)]


def test_a_term_with_the_column_of_an_earlier_one_is_left_out() -> None:
    """
    In a half fraction every interaction repeats a main column.

    :returns: None. A pass means only the three mains are kept.
    :rtype: None
    """
    assert distinct_terms(3, FRACTION) == [(0,), (1,), (2,)]


def test_a_term_with_the_negated_column_of_an_earlier_one_is_left_out() -> (
    None
):
    """
    A column equal to the negative of an earlier one is left out, and the
    terms after it are still looked at.

    :returns: None. A pass means b is dropped and a*b is kept.
    :rtype: None
    """
    assert distinct_terms(2, OPPOSITE) == [(0,), (0, 1)]
