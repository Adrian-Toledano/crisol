"""Tests for the half-fraction designs, resolution and alias labels.

The file is ordered constants, helpers, then tests.
"""

import re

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

SIX_ALIASES = {
    "A": ("BCE", "DEF", "ABCDF"),
    "B": ("ACE", "CDF", "ABDEF"),
    "C": ("ABE", "BDF", "ACDEF"),
    "D": ("AEF", "BCF", "ABCDE"),
    "E": ("ABC", "ADF", "BCDEF"),
    "F": ("ADE", "BCD", "ABCEF"),
    "AB": ("CE", "ACDF", "BDEF"),
    "AC": ("BE", "ABDF", "CDEF"),
    "AD": ("EF", "ABCF", "BCDE"),
    "AE": ("BC", "DF", "ABCDEF"),
    "AF": ("DE", "ABCD", "BCEF"),
    "BC": ("AE", "DF", "ABCDEF"),
    "BD": ("CF", "ABEF", "ACDE"),
    "BE": ("AC", "ABDF", "CDEF"),
    "BF": ("CD", "ABDE", "ACEF"),
    "CD": ("BF", "ABDE", "ACEF"),
    "CE": ("AB", "ACDF", "BDEF"),
    "CF": ("BD", "ABEF", "ACDE"),
    "DE": ("AF", "ABCD", "BCEF"),
    "DF": ("AE", "BC", "ABCDEF"),
    "EF": ("AD", "ABCF", "BCDE"),
}

SEVEN_ALIASES = {
    "A": (
        "BD",
        "CE",
        "FG",
        "BCG",
        "BEF",
        "CDF",
        "DEG",
        "ABCF",
        "ABEG",
        "ACDG",
        "ADEF",
        "ABCDE",
        "ABDFG",
        "ACEFG",
        "BCDEFG",
    ),
    "B": (
        "AD",
        "CF",
        "EG",
        "ACG",
        "AEF",
        "CDE",
        "DFG",
        "ABCE",
        "ABFG",
        "BCDG",
        "BDEF",
        "ABCDF",
        "ABDEG",
        "BCEFG",
        "ACDEFG",
    ),
    "C": (
        "AE",
        "BF",
        "DG",
        "ABG",
        "ADF",
        "BDE",
        "EFG",
        "ABCD",
        "ACFG",
        "BCEG",
        "CDEF",
        "ABCEF",
        "ACDEG",
        "BCDFG",
        "ABDEFG",
    ),
    "D": (
        "AB",
        "CG",
        "EF",
        "ACF",
        "AEG",
        "BCE",
        "BFG",
        "ACDE",
        "ADFG",
        "BCDF",
        "BDEG",
        "ABCDG",
        "ABDEF",
        "CDEFG",
        "ABCEFG",
    ),
    "E": (
        "AC",
        "BG",
        "DF",
        "ABF",
        "ADG",
        "BCD",
        "CFG",
        "ABDE",
        "AEFG",
        "BCEF",
        "CDEG",
        "ABCEG",
        "ACDEF",
        "BDEFG",
        "ABCDFG",
    ),
    "F": (
        "AG",
        "BC",
        "DE",
        "ABE",
        "ACD",
        "BDG",
        "CEG",
        "ABDF",
        "ACEF",
        "BEFG",
        "CDFG",
        "ABCFG",
        "ADEFG",
        "BCDEF",
        "ABCDEG",
    ),
    "G": (
        "AF",
        "BE",
        "CD",
        "ABC",
        "ADE",
        "BDF",
        "CEF",
        "ABDG",
        "ACEG",
        "BCFG",
        "DEFG",
        "ABEFG",
        "ACDFG",
        "BCDEG",
        "ABCDEF",
    ),
    "AB": (
        "D",
        "CG",
        "EF",
        "ACF",
        "AEG",
        "BCE",
        "BFG",
        "ACDE",
        "ADFG",
        "BCDF",
        "BDEG",
        "ABCDG",
        "ABDEF",
        "CDEFG",
        "ABCEFG",
    ),
    "AF": (
        "G",
        "BE",
        "CD",
        "ABC",
        "ADE",
        "BDF",
        "CEF",
        "ABDG",
        "ACEG",
        "BCFG",
        "DEFG",
        "ABEFG",
        "ACDFG",
        "BCDEG",
        "ABCDEF",
    ),
    "DG": (
        "C",
        "AE",
        "BF",
        "ABG",
        "ADF",
        "BDE",
        "EFG",
        "ABCD",
        "ACFG",
        "BCEG",
        "CDEF",
        "ABCEF",
        "ACDEG",
        "BCDFG",
        "ABDEFG",
    ),
    "EF": (
        "D",
        "AB",
        "CG",
        "ACF",
        "AEG",
        "BCE",
        "BFG",
        "ACDE",
        "ADFG",
        "BCDF",
        "BDEG",
        "ABCDG",
        "ABDEF",
        "CDEFG",
        "ABCEFG",
    ),
}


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


def alias_table(
    aliases: tuple[AliasGroup, ...],
) -> dict[str, tuple[str, ...]]:
    """
    Index the alias groups by effect.

    :param tuple[AliasGroup, ...] aliases: The alias groups.
    :returns: A mapping from effect label to its aliased labels.
    :rtype: dict[str, tuple[str, ...]]
    """
    return {group.effect: group.aliased_with for group in aliases}


def test_six_factor_alias_table_matches_the_hand_derivation() -> None:
    """
    The full table of 2^(6-2) with E=ABC and F=BCD, short labels first.

    :returns: None; a pass means every effect lists its aliases (the words
        are ABCE, BCDF and ADEF) in length then letter order.
    :rtype: None
    """
    fraction = build_fraction(6)
    table = alias_table(fraction.aliases)
    assert table == SIX_ALIASES
    assert list(table) == list(SIX_ALIASES)


def test_seven_factor_fraction_matches_the_hand_derivation() -> None:
    """
    The standard 2^(7-4) design is resolution 3 with every effect mixed.

    :returns: None; a pass means 8 rows, resolution 3 and the aliases of
        every main effect and a few pairs in order.
    :rtype: None
    """
    fraction = build_fraction(7)
    table = alias_table(fraction.aliases)
    assert len(fraction.rows) == 8
    assert fraction.resolution == 3
    assert len(table) == 7 + 21
    for effect, expected in SEVEN_ALIASES.items():
        assert table[effect] == expected


def test_generated_columns_are_the_products_of_their_sources() -> None:
    """
    E=ABC and F=BCD define the last two columns of the six-factor box.

    :returns: None; a pass means each row has E equal to A*B*C and F equal
        to B*C*D, and the first four columns are the full box.
    :rtype: None
    """
    rows = build_fraction(6).rows
    assert len({row[:4] for row in rows}) == 16
    for a, b, c, d, e, f in rows:
        assert e == a * b * c
        assert f == b * c * d


def test_a_generator_from_one_source_copies_that_column() -> None:
    """
    D=A makes D identical to A, which is resolution two.

    :returns: None; a pass means D equals A in every row and the alias of
        A is D first.
    :rtype: None
    """
    fraction = build_fraction(4, ("D=A",))
    assert fraction.resolution == 2
    assert all(row[3] == row[0] for row in fraction.rows)
    assert alias_table(fraction.aliases)["A"][0] == "D"


@pytest.mark.parametrize("word", ["D=", "=AB", "DE=AB", "D", "D=AB=C"])
def test_a_malformed_generator_word_is_refused(word: str) -> None:
    """
    A word needs one target letter, an equals sign and some sources.

    :param str word: The generator word.
    :returns: None; a pass means ValueError about the form.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"form|unknown"):
        build_fraction(4, (word,))


@pytest.mark.parametrize("word", ["D=aB", "D=@B", "D=[B", "d=AB"])
def test_only_capital_letters_name_factors(word: str) -> None:
    """
    Lower case and neighbours of the capital range are unknown factors.

    :param str word: The generator word.
    :returns: None; a pass means ValueError saying unknown or form.
    :rtype: None
    """
    with pytest.raises(ValueError, match="unknown"):
        build_fraction(4, (word,))


def test_all_factors_generated_is_refused() -> None:
    """
    A fraction needs at least one base factor.

    :returns: None; a pass means ValueError for two generators of two
        factors that are not each other's sources.
    :rtype: None
    """
    with pytest.raises(ValueError, match="base"):
        build_fraction(2, ("A=B", "B=A"))


def test_generator_errors_read_in_full() -> None:
    """
    Each refusal says exactly what is wrong.

    :returns: None; a pass means the whole message of each case.
    :rtype: None
    """
    cases = [
        (4, ("D=AB", "D=AC"), "a generator target is used twice"),
        (5, ("D=AB", "E=AD"), "a source must be a base factor, not generated"),
        (2, ("A=B", "B=A"), "a source must be a base factor, not generated"),
        (4, ("DE=AB",), "generator must have the form D=ABC: 'DE=AB'"),
        (4, ("D=A=B",), "unknown factor letter '=' in 'D=A=B'"),
    ]
    for count, words, message in cases:
        with pytest.raises(ValueError, match=re.escape(message)):
            build_fraction(count, words)
    with pytest.raises(
        ValueError, match=r"list the generators in the design$"
    ):
        build_fraction(2)
