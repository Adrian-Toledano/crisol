"""Resume a stopped experiment: which planned runs are not done yet.

A run is done when `runs.csv` holds a record for its order, whatever its
status. A failed or dirty run is kept in the file and is not offered again,
so a block that stopped resumes after the last record without repeating
anything. The file is ordered functions only.
"""

from collections.abc import Sequence

from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunRecord


def remaining_runs(
    plan: DesignPlan,
    records: Sequence[RunRecord],
    block: int | None = None,
) -> tuple[PlannedRun, ...]:
    """
    List the planned runs that have no record yet, in plan order.

    :param DesignPlan plan: The design.
    :param Sequence[RunRecord] records: The runs already in the file.
    :param int | None block: Only this block, or None for every block.
    :returns: The runs still to do.
    :rtype: tuple[PlannedRun, ...]
    """
    done = {record.planned.order for record in records}
    return tuple(
        run
        for run in plan.runs
        if run.order not in done and (block is None or run.block == block)
    )
