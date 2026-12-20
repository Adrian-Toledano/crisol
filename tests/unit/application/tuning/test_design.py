"""Tests for the coded full factorial design.

The file is ordered constants, helpers, then tests.
"""

from crisol.application.tuning.design import build_design
from crisol.domain.tuning import Design, DesignType
from crisol.domain.tuning_runs import RunKind
from tests.unit.application.tuning.test_design_helpers import (
    BATCH,
    CTX,
    KV,
    make_experiment,
    numeric,
)

TWO_FACTORS = (numeric("a"), numeric("b"))


def design_of(centers: int, replicates: int) -> Design:
    """
    Build a full design.

    :param int centers: The center points.
    :param int replicates: The replicates.
    :returns: The design.
    :rtype: Design
    """
    return Design(DesignType.FULL, centers, replicates)


def test_corners_are_in_standard_order() -> None:
    """
    The first factor changes fastest across the corners.

    :returns: None; a pass means two factors give the four corners in
        Yates order with std_order 1 to 4 (read by std_order, since the
        run order is shuffled).
    :rtype: None
    """
    experiment = make_experiment(TWO_FACTORS, design_of(0, 1))
    plan = build_design(experiment)
    runs = sorted(plan.runs, key=lambda r: r.std_order)
    assert [r.coded for r in runs] == [
        (-1, -1),
        (1, -1),
        (-1, 1),
        (1, 1),
    ]
    assert [r.std_order for r in runs] == [1, 2, 3, 4]
    assert {r.kind for r in plan.runs} == {RunKind.CORNER}


def test_replicates_repeat_every_corner() -> None:
    """
    Each replicate holds all the corners once.

    :returns: None; a pass means 3 factors and 2 replicates give 16
        corner runs, 8 per replicate number.
    :rtype: None
    """
    experiment = make_experiment(design=design_of(0, 2))
    plan = build_design(experiment)
    assert len(plan.runs) == 16
    assert [r.replicate for r in plan.runs].count(1) == 8
    assert [r.replicate for r in plan.runs].count(2) == 8


def test_orders_count_from_one_without_gaps() -> None:
    """
    The run order is the position in the plan.

    :returns: None; a pass means orders are 1 to N in sequence.
    :rtype: None
    """
    plan = build_design(make_experiment(design=design_of(2, 2)))
    assert [r.order for r in plan.runs] == list(range(1, 19))


def test_center_points_use_numeric_zero() -> None:
    """
    A center run is zero on numeric factors and has std_order 0.

    :returns: None; a pass means two numeric factors give centers at
        (0, 0), counted by the design's center_points.
    :rtype: None
    """
    experiment = make_experiment(TWO_FACTORS, design_of(3, 1))
    plan = build_design(experiment)
    centers = [r for r in plan.runs if r.kind is RunKind.CENTER]
    assert [c.coded for c in centers] == [(0, 0)] * 3
    assert {c.std_order for c in centers} == {0}


def test_categorical_center_cycles_through_levels() -> None:
    """
    A categorical factor takes -1, +1, -1 over successive centers.

    :returns: None; a pass means the third column of three centers is
        -1, +1, -1 while the numeric columns stay 0.
    :rtype: None
    """
    experiment = make_experiment((CTX, BATCH, KV), design_of(3, 1))
    plan = build_design(experiment)
    centers = [r for r in plan.runs if r.kind is RunKind.CENTER]
    assert [c.coded for c in centers] == [
        (0, 0, -1),
        (0, 0, 1),
        (0, 0, -1),
    ]


def test_centers_are_spread_over_replicates() -> None:
    """
    Center j belongs to replicate (j mod replicates) + 1.

    :returns: None; a pass means two centers and two replicates put one
        center in each replicate.
    :rtype: None
    """
    plan = build_design(make_experiment(design=design_of(2, 2)))
    centers = [r for r in plan.runs if r.kind is RunKind.CENTER]
    assert [c.replicate for c in centers] == [1, 2]


def test_full_design_has_no_resolution_or_aliases() -> None:
    """
    A full design reports the factor names and no aliasing.

    :returns: None; a pass means resolution is None, aliases are empty
        and the names follow the file order.
    :rtype: None
    """
    plan = build_design(make_experiment())
    assert plan.resolution is None
    assert plan.aliases == ()
    assert plan.factor_names == ("ctx", "batch", "kv_type")
    assert plan.blocks == 2
