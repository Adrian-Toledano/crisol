"""Tests for main and two-factor effects with alias labels.

The file is ordered constants, then tests.
"""

import pytest

from crisol.application.tuning.effects import Effect, compute_effects
from crisol.domain.tuning_runs import (
    AliasGroup,
    RunKind,
    RunStatus,
)
from tests.unit.application.tuning.analysis_support import (
    corners,
    make_plan,
    make_record,
    make_records,
)

NAMES_AB = ("a", "b")
VALUES_AB = [10.0, 20.0, 14.0, 30.0]
THIRD_ROWS = [
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (1.0, 1.0, 1.0),
]
THIRD_VALUES = [10.0, 20.0, 14.0, 30.0]
THIRD_ALIASES = (
    AliasGroup("A", ("BC",)),
    AliasGroup("B", ("AC",)),
    AliasGroup("C", ("AB",)),
)


def by_term(effects: tuple[Effect, ...]) -> dict[str, Effect]:
    """
    Index effects by their term.

    :param tuple[Effect, ...] effects: The effects.
    :returns: A mapping from term to effect.
    :rtype: dict[str, Effect]
    """
    return {e.term: e for e in effects}


def test_main_and_interaction_effects_match_hand_computation() -> None:
    """
    A 2x2 design gives the effects worked out by hand.

    :returns: None. A pass means a is 13, b is 7 and a*b is 3.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    found = by_term(compute_effects(plan, records, "tps"))
    assert found["a"].effect == pytest.approx(13.0)
    assert found["b"].effect == pytest.approx(7.0)
    assert found["a*b"].effect == pytest.approx(3.0)


def test_effects_list_mains_first_then_interactions() -> None:
    """
    The order is the factor order, then the pairs.

    :returns: None. A pass means the terms are a, b, a*b.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    terms = [e.term for e in compute_effects(plan, records, "tps")]
    assert terms == ["a", "b", "a*b"]


def test_a_full_design_has_no_alias_labels() -> None:
    """
    Without alias groups every effect has empty aliases.

    :returns: None. A pass means each aliases tuple is empty.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    found = compute_effects(plan, records, "tps")
    assert all(e.aliases == () for e in found)


def test_a_fraction_carries_alias_names_and_drops_duplicates() -> None:
    """
    In a half fraction an interaction equal to a main effect is not listed.

    :returns: None. A pass means a is mixed with b*c and a*b, which
        repeats c, is left out.
    :rtype: None
    """
    records = make_records(THIRD_ROWS, THIRD_VALUES)
    plan = make_plan(
        ("a", "b", "c"), records, aliases=THIRD_ALIASES, resolution=3
    )
    found = by_term(compute_effects(plan, records, "tps"))
    assert found["a"].aliases == ("b*c",)
    assert found["c"].aliases == ("a*b",)
    assert set(found) == {"a", "b", "c"}


def test_effects_ignore_centers_failed_runs_and_other_kinds() -> None:
    """
    Only usable corner runs count.

    :returns: None. A pass means extra center, failed and baseline runs
        leave the effects unchanged.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    extras = [
        make_record(5, (0.0, 0.0), 999.0, kind=RunKind.CENTER),
        make_record(6, (1.0, 1.0), 999.0, status=RunStatus.FAILED),
        make_record(7, (1.0, 1.0), 999.0, kind=RunKind.BASELINE),
        make_record(8, (1.0, -1.0), None),
    ]
    plan = make_plan(NAMES_AB, records)
    found = by_term(compute_effects(plan, records + extras, "tps"))
    assert found["a"].effect == pytest.approx(13.0)


def test_effects_refuse_a_factor_with_a_missing_level() -> None:
    """
    An effect needs runs at both levels.

    :returns: None. A pass means a ValueError naming the term.
    :rtype: None
    """
    records = make_records([(1.0, -1.0), (1.0, 1.0)], [1.0, 2.0])
    plan = make_plan(NAMES_AB, records)
    with pytest.raises(ValueError, match="a"):
        compute_effects(plan, records, "tps")
