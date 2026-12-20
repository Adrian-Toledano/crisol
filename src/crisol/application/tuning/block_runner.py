"""Run a block of planned runs, in order, resuming where it stopped.

A block is one sitting. The runs that have no record yet are done in plan
order. The block ends when every run is done, when the user presses Ctrl-C
(the run in progress is lost, not recorded, and is offered again next
time) or when the time budget is used up. The budget is checked BEFORE
each run, so a run that starts is allowed to finish.

The file is ordered functions only.
"""

from crisol.application.tuning.resume import remaining_runs
from crisol.application.tuning.run_one import RunDeps, run_one
from crisol.application.tuning.store import read_runs
from crisol.application.tuning.tools import (
    BlockResult,
    ProgressFn,
    StopReason,
)
from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunRecord

SECONDS_PER_MINUTE = 60.0


def run_block(
    deps: RunDeps,
    plan: DesignPlan,
    block: int,
    max_minutes: float | None,
    on_progress: ProgressFn,
) -> BlockResult:
    """
    Run the runs of one block that are not recorded yet.

    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The design.
    :param int block: The block to run, 1 or more.
    :param float | None max_minutes: The time budget in minutes, or None
        for no limit.
    :param ProgressFn on_progress: Called with each record as soon as it
        is stored.
    :returns: What was done, what is left and why it ended.
    :rtype: BlockResult
    :raises RunStoreError: If the results folder belongs to another
        experiment or a row cannot be read.
    :raises OSError: If a results file cannot be read or written.
    """
    records = read_runs(deps.runs_path, deps.experiment)
    pending = remaining_runs(plan, records, block)
    started = deps.clock()
    done: list[RunRecord] = []
    reason = StopReason.FINISHED
    for planned in pending:
        if over_budget(deps, started, max_minutes):
            reason = StopReason.TIME_BUDGET
            break
        record = run_or_stop(deps, planned)
        if record is None:
            reason = StopReason.INTERRUPTED
            break
        done.append(record)
        on_progress(record)
    return BlockResult(block, tuple(done), len(pending) - len(done), reason)


def over_budget(
    deps: RunDeps, started: float, max_minutes: float | None
) -> bool:
    """
    Tell whether the time budget is used up.

    :param RunDeps deps: Holds the clock.
    :param float started: The clock value when the block started.
    :param float | None max_minutes: The budget, or None for none.
    :returns: True when the elapsed time reached the budget.
    :rtype: bool
    """
    if max_minutes is None:
        return False
    elapsed = deps.clock() - started
    return elapsed >= max_minutes * SECONDS_PER_MINUTE


def run_or_stop(deps: RunDeps, planned: PlannedRun) -> RunRecord | None:
    """
    Run one run, turning Ctrl-C into "stop".

    :param RunDeps deps: What a run needs.
    :param PlannedRun planned: The run.
    :returns: The record, or None when the user interrupted the run.
    :rtype: RunRecord | None
    """
    try:
        return run_one(deps, planned)
    except KeyboardInterrupt:
        return None
