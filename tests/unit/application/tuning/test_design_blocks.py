"""Tests for blocks by replicate and seeded randomization in a block.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace

from crisol.application.tuning.design import build_design
from crisol.domain.tuning import Design, DesignType
from crisol.domain.tuning_runs import PlannedRun
from tests.unit.application.tuning.test_design_helpers import make_experiment

DESIGN = Design(DesignType.FULL, 2, 3)


def runs_of_block(
    runs: tuple[PlannedRun, ...], block: int
) -> list[PlannedRun]:
    """
    Pick the runs of one block.

    :param tuple[PlannedRun, ...] runs: All runs.
    :param int block: The block number.
    :returns: Its runs, in execution order.
    :rtype: list[PlannedRun]
    """
    return [run for run in runs if run.block == block]


def test_each_replicate_is_a_block() -> None:
    """
    A block holds exactly the runs of one replicate.

    :returns: None; a pass means 3 replicates give 3 blocks and every
        run's block equals its replicate.
    :rtype: None
    """
    plan = build_design(make_experiment(design=DESIGN))
    assert plan.blocks == 3
    assert all(run.block == run.replicate for run in plan.runs)


def test_blocks_run_one_after_the_other() -> None:
    """
    The execution order never goes back to an earlier block.

    :returns: None; a pass means the block numbers never decrease along
        the run order.
    :rtype: None
    """
    plan = build_design(make_experiment(design=DESIGN))
    blocks = [run.block for run in plan.runs]
    assert blocks == sorted(blocks)


def test_a_block_has_every_corner_once_and_its_centers() -> None:
    """
    No corner is lost or doubled by the shuffle.

    :returns: None; a pass means the 8 std orders appear once per block,
        plus the block's center points.
    :rtype: None
    """
    plan = build_design(make_experiment(design=DESIGN))
    first = runs_of_block(plan.runs, 1)
    assert sorted(r.std_order for r in first if r.std_order) == list(
        range(1, 9)
    )
    assert len(first) == 9


def test_order_inside_a_block_is_shuffled() -> None:
    """
    The corners of a block are not left in standard order.

    :returns: None; a pass means the std orders of block 1 differ from
        their sorted order for the seed used.
    :rtype: None
    """
    plan = build_design(make_experiment(design=DESIGN))
    std = [r.std_order for r in runs_of_block(plan.runs, 1)]
    assert std != sorted(std)


def test_the_same_seed_gives_the_same_plan() -> None:
    """
    The design is a pure function of the experiment.

    :returns: None; a pass means two builds are equal.
    :rtype: None
    """
    experiment = make_experiment(design=DESIGN)
    assert build_design(experiment) == build_design(experiment)


def test_another_seed_gives_another_order() -> None:
    """
    The seed changes the shuffle.

    :returns: None; a pass means seeds 7 and 8 order the runs
        differently while holding the same runs.
    :rtype: None
    """
    first = build_design(make_experiment(design=DESIGN, seed=7))
    other = build_design(make_experiment(design=DESIGN, seed=8))
    assert [r.std_order for r in first.runs] != [
        r.std_order for r in other.runs
    ]
    assert sorted(r.coded for r in first.runs) == sorted(
        r.coded for r in other.runs
    )


def test_blocks_are_shuffled_independently() -> None:
    """
    Two blocks of the same seed do not share one order.

    :returns: None; a pass means the corner order of block 1 differs from
        that of block 2.
    :rtype: None
    """
    plan = build_design(make_experiment(design=DESIGN))
    first = [r.std_order for r in runs_of_block(plan.runs, 1) if r.std_order]
    second = [r.std_order for r in runs_of_block(plan.runs, 2) if r.std_order]
    assert first != second


def test_a_single_replicate_is_one_block() -> None:
    """
    One replicate gives one block.

    :returns: None; a pass means blocks is 1 and every run is in it.
    :rtype: None
    """
    design = replace(DESIGN, replicates=1)
    plan = build_design(make_experiment(design=design))
    assert plan.blocks == 1
    assert {run.block for run in plan.runs} == {1}
