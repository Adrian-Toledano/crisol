"""Tests for resuming a stopped experiment.

The file is ordered constants, helpers, then tests.
"""

from crisol.application.tuning.resume import remaining_runs
from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunStatus
from tests.unit.application.tuning.store_support import (
    make_planned,
    make_record,
)


def make_plan() -> DesignPlan:
    """
    Build a plan of four runs, two in each block.

    :returns: The plan.
    :rtype: DesignPlan
    """
    runs = (
        make_planned(1, 1),
        make_planned(2, 1),
        make_planned(3, 2),
        make_planned(4, 2),
    )
    return DesignPlan(("ctx", "kv_type"), runs, 2, None, ())


def orders(runs: tuple[PlannedRun, ...]) -> list[int]:
    """
    List the run orders.

    :param tuple[PlannedRun, ...] runs: Planned runs.
    :returns: Their orders.
    :rtype: list[int]
    """
    return [run.order for run in runs]


def test_nothing_done_leaves_every_run() -> None:
    """
    With no records every planned run is still to do, in order.

    :returns: None. A pass means all four orders come back.
    :rtype: None
    """
    assert orders(remaining_runs(make_plan(), ())) == [1, 2, 3, 4]


def test_finished_runs_are_not_repeated() -> None:
    """
    A run that has a record is not planned again.

    :returns: None. A pass means only the runs without a record remain.
    :rtype: None
    """
    records = (make_record(1), make_record(2))

    assert orders(remaining_runs(make_plan(), records)) == [3, 4]


def test_failed_and_dirty_runs_are_kept_not_repeated() -> None:
    """
    A failed or dirty run stays in the file and counts as done.

    :returns: None. A pass means neither is offered again.
    :rtype: None
    """
    records = (
        make_record(1, RunStatus.FAILED),
        make_record(2, RunStatus.DIRTY),
    )

    assert orders(remaining_runs(make_plan(), records)) == [3, 4]


def test_a_block_limits_the_remaining_runs() -> None:
    """
    Asking for one block returns only that block's runs not done yet.

    :returns: None. A pass means block 2 runs come back, none of block 1.
    :rtype: None
    """
    records = (make_record(3, block=2),)

    assert orders(remaining_runs(make_plan(), records, block=2)) == [4]
    assert orders(remaining_runs(make_plan(), records, block=1)) == [1, 2]
