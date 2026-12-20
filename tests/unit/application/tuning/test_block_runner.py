"""Tests for running a block of planned runs.

The file is ordered constants, then tests.
"""

from pathlib import Path

from crisol.application.tuning.block_runner import run_block
from crisol.application.tuning.design import build_design
from crisol.application.tuning.store import read_runs
from crisol.application.tuning.tools import StopReason
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.tuning import Design, DesignType
from crisol.domain.tuning_runs import DesignPlan, RunRecord
from tests.unit.application.tuning.runner_support import LOW, Rig, make_rig

DESIGN = Design(DesignType.FULL, center_points=0, replicates=2)


def setup(tmp_path: Path) -> tuple[Rig, DesignPlan]:
    """
    Build a rig and a two-block design of four runs per block.

    :param Path tmp_path: The results folder.
    :returns: The rig and the plan.
    :rtype: tuple[Rig, DesignPlan]
    """
    rig = make_rig(tmp_path, design=DESIGN)
    return rig, build_design(rig.deps.experiment)


def test_runs_every_run_of_the_block_in_plan_order(tmp_path: Path) -> None:
    """
    Specify a block that finishes.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the four runs of block 1 are done in
        plan order, nothing is left and the reason is FINISHED.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    seen: list[RunRecord] = []
    result = run_block(rig.deps, plan, 1, None, seen.append)
    wanted = [r.order for r in plan.runs if r.block == 1]
    assert [r.planned.order for r in result.done] == wanted
    assert [r.planned.order for r in seen] == wanted
    assert (result.remaining, result.stopped_by) == (0, StopReason.FINISHED)


def test_a_second_call_resumes_after_the_recorded_runs(
    tmp_path: Path,
) -> None:
    """
    Specify resuming.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a call with a 0-minute budget does
        nothing, and a later call without one does all four runs once.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    first = run_block(rig.deps, plan, 1, 0.0, lambda _: None)
    assert (first.done, first.remaining) == ((), 4)
    run_block(rig.deps, plan, 1, None, lambda _: None)
    again = run_block(rig.deps, plan, 1, None, lambda _: None)
    assert again.done == ()
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert len(rows) == 4


def test_stops_before_a_run_when_the_budget_is_used(tmp_path: Path) -> None:
    """
    Specify the time budget.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means that with a budget of one run's
        length, the second run does not start and the reason is
        TIME_BUDGET.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    ticks: list[RunRecord] = []

    def spend(record: RunRecord) -> None:
        ticks.append(record)
        rig.clock.sleep(60.0)

    result = run_block(rig.deps, plan, 1, 1.0, spend)
    assert len(result.done) == 1
    assert result.remaining == 3
    assert result.stopped_by is StopReason.TIME_BUDGET


def test_ctrl_c_stops_the_block_and_keeps_the_finished_runs(
    tmp_path: Path,
) -> None:
    """
    Specify the interrupt.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means an interrupt during the second run
        ends the block as INTERRUPTED, keeps the first record and leaves
        three runs to do.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    original = rig.deps.runtime.unload_all
    calls = {"n": 0}

    def unload_then_interrupt() -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        original()

    rig.runtime.unload_all = unload_then_interrupt  # type: ignore[method-assign]
    result = run_block(rig.deps, plan, 1, None, lambda _: None)
    assert result.stopped_by is StopReason.INTERRUPTED
    assert len(result.done) == 1
    assert result.remaining == 3
    assert len(read_runs(rig.deps.runs_path, rig.deps.experiment)) == 1


def test_only_the_asked_block_is_run(tmp_path: Path) -> None:
    """
    Specify the block filter.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means block 2 runs only its own runs.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    result = run_block(rig.deps, plan, 2, None, lambda _: None)
    assert {r.planned.block for r in result.done} == {2}
    assert result.block == 2


def test_failed_runs_do_not_stop_the_block(tmp_path: Path) -> None:
    """
    Specify that a failed run is recorded and the block goes on.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means all four runs are recorded as failed
        when the server is down, and the reason is FINISHED.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    rig.provider.error = ProviderUnavailable("down")
    result = run_block(rig.deps, plan, 1, None, lambda _: None)
    assert len(result.done) == 4
    assert result.stopped_by is StopReason.FINISHED
    assert all(not r.usable for r in result.done)


def test_the_budget_is_in_minutes_not_seconds(tmp_path: Path) -> None:
    """
    Specify the unit of the time budget.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means that with about 63 s per run and a
        budget of 2.5 minutes, three runs start (the third at about 126 s)
        and the fourth does not.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[LOW], design=DESIGN)
    plan = build_design(rig.deps.experiment)

    def spend(record: RunRecord) -> None:
        del record
        rig.clock.sleep(60.0)

    result = run_block(rig.deps, plan, 1, 2.5, spend)
    assert len(result.done) == 3
    assert result.remaining == 1
    assert result.stopped_by is StopReason.TIME_BUDGET


def test_the_budget_counts_from_the_start_of_the_block(
    tmp_path: Path,
) -> None:
    """
    Specify that only the time spent in the block counts.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a clock that already reads 1000 s
        does not use up a 10-minute budget, so all four runs are done.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    rig.clock.now = 1000.0
    result = run_block(rig.deps, plan, 1, 10.0, lambda _: None)
    assert len(result.done) == 4
    assert result.stopped_by is StopReason.FINISHED
