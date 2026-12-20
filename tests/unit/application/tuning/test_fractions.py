"""Tests for the half-fraction designs, resolution and alias labels.

The file is ordered constants, helpers, then tests.
"""

import pytest

from crisol.application.tuning.design import build_design
from crisol.application.tuning.fractions import build_fraction
from crisol.domain.tuning import Design, DesignType
from crisol.domain.tuning_runs import AliasGroup
from tests.unit.application.tuning.test_design_helpers import (
    make_experiment,
    numeric,
)

THREE = tuple(numeric(name) for name in "abc")
FOUR = tuple(numeric(name) for name in "abcd")


def aliases_of(
    effect: str, aliases: tuple[AliasGroup, ...]
) -> tuple[str, ...]:
    """
    Find the labels an effect is mixed with.

    :param str effect: The effect label.
    :param tuple[AliasGroup, ...] aliases: The alias groups.
    :returns: Its aliased labels.
    :rtype: tuple[str, ...]
    """
    return next(a.aliased_with for a in aliases if a.effect == effect)


def test_three_factors_give_four_runs_of_resolution_three() -> None:
    """
    The standard 2^(3-1) design sets C equal to AB.

    :returns: None; a pass means 4 rows, C is the product of A and B and
        the resolution is 3.
    :rtype: None
    """
    fraction = build_fraction(3)
    assert len(fraction.rows) == 4
    assert all(row[2] == row[0] * row[1] for row in fraction.rows)
    assert fraction.resolution == 3


def test_three_factor_main_effects_mix_with_pairs() -> None:
    """
    In 2^(3-1) every main effect is mixed with a two-factor effect.

    :returns: None; a pass means A with BC, B with AC and C with AB.
    :rtype: None
    """
    aliases = build_fraction(3).aliases
    assert aliases_of("A", aliases) == ("BC",)
    assert aliases_of("B", aliases) == ("AC",)
    assert aliases_of("C", aliases) == ("AB",)


def test_four_factors_give_eight_runs_of_resolution_four() -> None:
    """
    The standard 2^(4-1) design sets D equal to ABC.

    :returns: None; a pass means 8 rows, resolution 4 and A mixed only
        with BCD while AB is mixed with CD.
    :rtype: None
    """
    fraction = build_fraction(4)
    assert len(fraction.rows) == 8
    assert fraction.resolution == 4
    assert aliases_of("A", fraction.aliases) == ("BCD",)
    assert aliases_of("AB", fraction.aliases) == ("CD",)


def test_five_factors_give_sixteen_runs_of_resolution_five() -> None:
    """
    The standard 2^(5-1) design has resolution 5.

    :returns: None; a pass means 16 rows and resolution 5.
    :rtype: None
    """
    fraction = build_fraction(5)
    assert len(fraction.rows) == 16
    assert fraction.resolution == 5


def test_six_factors_use_two_generators() -> None:
    """
    The standard 2^(6-2) design has E=ABC and F=BCD.

    :returns: None; a pass means 16 rows, resolution 4 and a main effect
        mixed with no two-factor effect.
    :rtype: None
    """
    fraction = build_fraction(6)
    assert len(fraction.rows) == 16
    assert fraction.resolution == 4
    for group in fraction.aliases:
        if len(group.effect) == 1:
            assert all(len(label) >= 3 for label in group.aliased_with)


def test_columns_are_balanced_and_orthogonal() -> None:
    """
    Every column has equal lows and highs, and columns are independent.

    :returns: None; a pass means each column sums to 0 and every pair of
        columns has a zero dot product, for 2^(5-1).
    :rtype: None
    """
    rows = build_fraction(5).rows
    columns = list(zip(*rows, strict=True))
    assert all(sum(column) == 0 for column in columns)
    for i, first in enumerate(columns):
        later = i + 1
        for second in columns[later:]:
            dot = sum(x * y for x, y in zip(first, second, strict=True))
            assert dot == 0


def test_custom_generators_replace_the_standard_ones() -> None:
    """
    A generator list chooses the fraction.

    :returns: None; a pass means "D=AB" on four factors gives resolution
        3 and D equal to the product of A and B.
    :rtype: None
    """
    fraction = build_fraction(4, ("D=AB",))
    assert fraction.resolution == 3
    assert all(row[3] == row[0] * row[1] for row in fraction.rows)


@pytest.mark.parametrize(
    ("count", "generators", "message"),
    [
        (2, (), "standard fraction"),
        (3, ("C=AX",), "unknown"),
        (3, ("C",), "form"),
        (2, ("A=B", "B=A"), "base"),
        (4, ("D=AB", "D=AC"), "twice"),
        (4, ("D=AE",), "unknown"),
        (4, ("D=AD",), "itself"),
        (5, ("D=AB", "E=AD"), "base"),
    ],
)
def test_bad_generators_are_refused(
    count: int, generators: tuple[str, ...], message: str
) -> None:
    """
    A fraction that cannot be built says why.

    :param int count: The factor count.
    :param tuple[str, ...] generators: The generators.
    :param str message: A word of the error.
    :returns: None; a pass means ValueError names the problem.
    :rtype: None
    """
    with pytest.raises(ValueError, match=message):
        build_fraction(count, generators)


def test_build_design_uses_the_fraction() -> None:
    """
    A fraction experiment gets the fraction's corners and labels.

    :returns: None; a pass means 3 factors, 1 replicate and no centers
        give 4 runs, resolution 3 and A mixed with BC.
    :rtype: None
    """
    design = Design(DesignType.FRACTION, 0, 1)
    plan = build_design(make_experiment(THREE, design))
    assert len(plan.runs) == 4
    assert plan.resolution == 3
    assert aliases_of("A", plan.aliases) == ("BC",)


def test_build_design_passes_listed_generators() -> None:
    """
    The generators of the design file reach the fraction.

    :returns: None; a pass means "D=AB" on four factors with two
        replicates and no centers gives 16 runs of resolution 3.
    :rtype: None
    """
    design = Design(DesignType.FRACTION, 0, 2, generators=("D=AB",))
    plan = build_design(make_experiment(FOUR, design))
    assert len(plan.runs) == 16
    assert plan.resolution == 3
