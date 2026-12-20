"""Tests for the confirmation plan.

The file is ordered constants, then tests.
"""

from dataclasses import replace

from crisol.application.tuning.confirm import (
    BEST_REPLICATES,
    confirmation_plan,
    shuffled_kinds,
)
from crisol.application.tuning.design import build_design
from crisol.application.tuning.resume import remaining_runs
from crisol.domain.tuning import Design, DesignType
from crisol.domain.tuning_runs import PlannedRun, RunKind
from tests.unit.application.tuning.test_design_helpers import make_experiment

EXPERIMENT = make_experiment(design=Design(DesignType.FULL, 2, 2))
DESIGN = build_design(EXPERIMENT)
BEST = (1.0, -1.0, 1.0)


def kinds(plan_runs: tuple[PlannedRun, ...]) -> list[RunKind]:
    """
    List the kinds of some planned runs.

    :param tuple[PlannedRun, ...] plan_runs: Planned runs.
    :returns: Their kinds.
    :rtype: list[RunKind]
    """
    return [run.kind for run in plan_runs]


def test_the_best_point_runs_three_times_beside_one_baseline() -> None:
    """
    Plan three best runs and one baseline run.

    :returns: None; a pass means the counts are 3 and 1.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    found = kinds(plan.runs)
    assert BEST_REPLICATES == 3
    assert found.count(RunKind.BEST) == 3
    assert found.count(RunKind.BASELINE) == 1
    assert len(found) == 4


def test_best_runs_carry_the_point_and_baseline_the_zero_point() -> None:
    """
    Code the best runs at the chosen point and the baseline at zero.

    :returns: None; a pass means each run has the right coded tuple.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    for run in plan.runs:
        expected = BEST if run.kind is RunKind.BEST else (0.0, 0.0, 0.0)
        assert run.coded == expected
        assert run.std_order == 0


def test_all_runs_share_one_new_block_after_the_design() -> None:
    """
    Put the confirmation in a block of its own.

    :returns: None; a pass means every run is in the block after the
        design's last one.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    assert {run.block for run in plan.runs} == {DESIGN.blocks + 1}
    assert plan.blocks == DESIGN.blocks + 1


def test_orders_continue_after_the_last_design_run() -> None:
    """
    Number the runs without clashing with the design's records.

    :returns: None; a pass means the orders follow on, without gaps.
    :rtype: None
    """
    last = max(run.order for run in DESIGN.runs)
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    assert [run.order for run in plan.runs] == list(range(last + 1, last + 5))


def test_the_order_is_shuffled_by_the_seed_and_repeatable() -> None:
    """
    Randomize the order inside the block from the experiment seed.

    :returns: None; a pass means the same seed gives the same order and
        some seed gives another one.
    :rtype: None
    """
    first = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    again = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    assert kinds(first.runs) == kinds(again.runs)
    orders = {
        tuple(
            kinds(
                confirmation_plan(
                    replace(EXPERIMENT, seed=seed), DESIGN, BEST
                ).runs
            )
        )
        for seed in range(20)
    }
    assert len(orders) > 1


def test_replicates_count_each_kind_from_one() -> None:
    """
    Number the replicates of the best point 1 to 3 and the baseline 1.

    :returns: None; a pass means the replicate numbers are those.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    best = sorted(r.replicate for r in plan.runs if r.kind is RunKind.BEST)
    base = [r.replicate for r in plan.runs if r.kind is RunKind.BASELINE]
    assert best == [1, 2, 3]
    assert base == [1]


def test_a_stopped_confirmation_resumes_with_the_runs_left() -> None:
    """
    Offer only the runs that have no record.

    :returns: None; a pass means remaining runs, restricted to the
        block, are the whole plan when nothing is done.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    left = remaining_runs(plan, (), DESIGN.blocks + 1)
    assert left == plan.runs


def test_the_plan_keeps_the_design_factors_and_has_no_aliases() -> None:
    """
    Specify the fields of the confirmation plan besides its runs.

    :returns: None; a pass means the plan has the factor names of the
        design, one block after it, and no resolution or aliases.
    :rtype: None
    """
    plan = confirmation_plan(EXPERIMENT, DESIGN, BEST)
    assert plan.factor_names == DESIGN.factor_names
    assert plan.blocks == DESIGN.blocks + 1
    assert plan.resolution is None
    assert plan.aliases == ()


def test_different_blocks_with_one_seed_give_different_orders() -> None:
    """
    Specify that the block number is part of the shuffle seed.

    :returns: None; a pass means some block numbers under one seed shuffle
        the members differently.
    :rtype: None
    """
    orders = {tuple(shuffled_kinds(1, block)) for block in range(1, 30)}
    assert len(orders) > 1


def test_the_plan_shuffle_depends_on_the_block_number() -> None:
    """
    Specify that the plan feeds its own block number to the shuffle.

    :returns: None; a pass means designs of different block counts under
        one seed give confirmation plans with different run orders.
    :rtype: None
    """
    orders = {
        tuple(
            kinds(
                confirmation_plan(
                    EXPERIMENT, replace(DESIGN, blocks=blocks), BEST
                ).runs
            )
        )
        for blocks in range(DESIGN.blocks, DESIGN.blocks + 30)
    }
    assert len(orders) > 1


def test_the_same_seed_and_block_always_give_the_same_order() -> None:
    """
    Specify that the shuffle is fully determined by seed and block.

    :returns: None. A pass means thirty calls with one seed and block give
        one order.
    :rtype: None
    """
    orders = {tuple(shuffled_kinds(5, 2)) for _ in range(30)}
    assert len(orders) == 1
