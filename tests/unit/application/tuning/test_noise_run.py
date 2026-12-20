"""Tests for the repeatability run and the worst-corner run.

The file is ordered constants, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.design import build_design
from crisol.application.tuning.noise_run import (
    run_feasibility,
    run_noise,
    worst_corner,
)
from crisol.application.tuning.store import append_run, read_runs
from crisol.application.tuning.tools import TuneError
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.tuning import Factor, FactorKind, Level, Measurement
from crisol.domain.tuning_runs import (
    DesignPlan,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
)
from tests.unit.application.tuning.runner_support import (
    HEADER,
    Rig,
    make_rig,
)
from tests.unit.application.tuning.store_support import (
    CTX,
    KV,
    make_record,
)

RESPONSES = ("gen_tps", "vram_used_mb")


def setup(
    tmp_path: Path, responses: tuple[str, ...] = RESPONSES
) -> tuple[Rig, DesignPlan]:
    """
    Build a rig and its design.

    :param Path tmp_path: The results folder.
    :param tuple[str, ...] responses: The responses to record.
    :returns: The rig and the plan.
    :rtype: tuple[Rig, DesignPlan]
    """
    measurement = Measurement(
        case="long",
        abort_if_foreign_gpu_mb_over=5000,
        cooldown_gpu_temp_c=70.0,
    )
    rig = make_rig(tmp_path, measurement=measurement, responses=responses)
    return rig, build_design(rig.deps.experiment)


def test_runs_the_baseline_the_asked_number_of_times(tmp_path: Path) -> None:
    """
    Specify the repeatability run.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means three baseline runs are stored, each
        after the unload of a restart, and the report counts three.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    seen: list[RunRecord] = []
    report = run_noise(rig.deps, plan, 3, seen.append)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.planned.kind for r in rows] == [RunKind.BASELINE] * 3
    assert len(seen) == 3
    assert rig.runtime.unloads == 3
    assert report.runs == 3


def test_baseline_runs_are_numbered_after_the_design(tmp_path: Path) -> None:
    """
    Specify that noise runs never look like design runs.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means every baseline order is above the
        last design order and they are all different.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    run_noise(rig.deps, plan, 2, lambda _: None)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    orders = [r.planned.order for r in rows]
    assert min(orders) > max(r.order for r in plan.runs)
    assert len(set(orders)) == len(orders)


def test_a_second_call_only_runs_what_is_missing(tmp_path: Path) -> None:
    """
    Specify resuming the noise run.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means asking for 2 then 3 runs gives 3
        stored runs, and asking again adds none.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    run_noise(rig.deps, plan, 2, lambda _: None)
    run_noise(rig.deps, plan, 3, lambda _: None)
    report = run_noise(rig.deps, plan, 3, lambda _: None)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert len(rows) == 3
    assert report.runs == 3


def test_reports_the_spread_of_each_measured_response(tmp_path: Path) -> None:
    """
    Specify the report content.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means each response has a mean and, with
        identical scripted runs, a spread of zero.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    report = run_noise(rig.deps, plan, 2, lambda _: None)
    by_name = {r.response: r for r in report.repeatability}
    assert set(by_name) == {"gen_tps", "vram_used_mb"}
    assert by_name["gen_tps"].mean == 100.0
    assert by_name["gen_tps"].sd == 0.0


def test_a_response_nobody_measured_is_left_out(tmp_path: Path) -> None:
    """
    Specify that an unavailable response is not reported as a zero.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a response that no run measured has
        no entry while the others do.
    :rtype: None
    """
    rig, plan = setup(tmp_path, ("gen_tps", "kv_cache_est_mb"))
    report = run_noise(rig.deps, plan, 2, lambda _: None)
    assert [r.response for r in report.repeatability] == ["gen_tps"]


def test_failed_baseline_runs_cannot_make_a_report(tmp_path: Path) -> None:
    """
    Specify the error when nothing was measured.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a down server gives a TuneError.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    rig.provider.error = ProviderUnavailable("down")
    with pytest.raises(TuneError, match="fewer than two"):
        run_noise(rig.deps, plan, 2, lambda _: None)


def test_fewer_than_two_runs_is_refused(tmp_path: Path) -> None:
    """
    Specify the minimum.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means asking for one run raises.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    with pytest.raises(ValueError, match=r"^runs must be at least 2$"):
        run_noise(rig.deps, plan, 1, lambda _: None)


def test_the_worst_corner_without_a_header_is_the_all_high_one(
    tmp_path: Path,
) -> None:
    """
    Specify the fallback.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the corner with every factor high is
        picked.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    assert worst_corner(rig.deps, plan).coded == (1.0, 1.0)


def test_the_worst_corner_with_a_header_has_the_biggest_kv_cache(
    tmp_path: Path,
) -> None:
    """
    Specify the pick by KV estimate.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the high-context, f16-cache corner
        (-1 is f16, the bigger cache) beats the high-context quantized
        one.
    :rtype: None
    """
    rig = make_rig(tmp_path, header=HEADER)
    plan = build_design(rig.deps.experiment)
    assert worst_corner(rig.deps, plan).coded == (1.0, -1.0)


def test_the_feasibility_run_runs_that_corner_once(tmp_path: Path) -> None:
    """
    Specify the feasibility run.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means one OK record of the all-high corner
        is stored and its context is the high value.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    record = run_feasibility(rig.deps, plan)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.planned.order for r in rows] == [record.planned.order]
    assert record.status is RunStatus.OK
    assert record.setting.context_length == 8192


def test_a_feasibility_failure_is_a_failed_record(tmp_path: Path) -> None:
    """
    Specify that a corner that cannot load is reported, not raised.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the record is FAILED with a reason.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    rig.provider.error = ProviderUnavailable("out of memory")
    record = run_feasibility(rig.deps, plan)
    assert record.status is RunStatus.FAILED
    assert "out of memory" in record.error


def test_no_valid_corner_is_an_error(tmp_path: Path) -> None:
    """
    Specify the empty case.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a design whose corners are all
        invalid raises TuneError.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    centers = tuple(r for r in plan.runs if r.kind is RunKind.CENTER)
    with pytest.raises(TuneError, match="no corner"):
        worst_corner(rig.deps, replace(plan, runs=centers))


def old_record(
    order: int, kind: RunKind, status: RunStatus = RunStatus.OK
) -> RunRecord:
    """
    Build a record of an earlier run, at the center point.

    :param int order: The run order.
    :param RunKind kind: Its kind.
    :param RunStatus status: How it ended.
    :returns: The record.
    :rtype: RunRecord
    """
    base = make_record(order, status)
    planned = PlannedRun(order, 2, 5, kind, 3, (0.0, 0.0))
    return replace(base, planned=planned)


def test_each_new_record_goes_to_the_progress_callback(
    tmp_path: Path,
) -> None:
    """
    Specify what the progress callback receives.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the callback gets the stored records.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    seen: list[RunRecord] = []
    run_noise(rig.deps, plan, 2, seen.append)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert seen == list(rows)


def test_failed_and_other_kind_runs_do_not_count_as_baselines(
    tmp_path: Path,
) -> None:
    """
    Specify which earlier runs count towards the wanted baseline runs.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a failed baseline and a usable corner
        count for nothing, so two new usable baseline runs are made and
        the report counts two.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    path = rig.deps.runs_path
    experiment = rig.deps.experiment
    append_run(
        path, experiment, old_record(100, RunKind.BASELINE, RunStatus.FAILED)
    )
    append_run(path, experiment, old_record(101, RunKind.CORNER))
    report = run_noise(rig.deps, plan, 2, lambda _: None)
    rows = read_runs(path, experiment)
    assert len(rows) == 4
    assert rig.runtime.unloads == 2
    assert report.runs == 2


def test_a_new_baseline_run_is_numbered_from_the_baselines_so_far(
    tmp_path: Path,
) -> None:
    """
    Specify the numbering of a new baseline run.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means that after one failed baseline and
        one corner, the new runs are replicates 2 and 3 of block 1, at
        the zero point, with orders just after the last one.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    path = rig.deps.runs_path
    experiment = rig.deps.experiment
    append_run(
        path, experiment, old_record(100, RunKind.BASELINE, RunStatus.FAILED)
    )
    append_run(path, experiment, old_record(101, RunKind.CORNER))
    run_noise(rig.deps, plan, 2, lambda _: None)
    new = read_runs(path, experiment)[2:]
    assert [r.planned.replicate for r in new] == [2, 3]
    assert [r.planned.order for r in new] == [102, 103]
    assert {r.planned.block for r in new} == {1}
    assert {r.planned.std_order for r in new} == {0}
    assert {r.planned.coded for r in new} == {(0.0, 0.0)}
    assert {r.planned.kind for r in new} == {RunKind.BASELINE}


def test_a_response_nobody_measured_does_not_hide_the_next(
    tmp_path: Path,
) -> None:
    """
    Specify that an unmeasured response in front is skipped, not final.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the measured response after it is
        still reported.
    :rtype: None
    """
    rig, plan = setup(tmp_path, ("kv_cache_est_mb", "gen_tps"))
    report = run_noise(rig.deps, plan, 2, lambda _: None)
    assert [r.response for r in report.repeatability] == ["gen_tps"]


def test_the_empty_report_has_its_exact_message(tmp_path: Path) -> None:
    """
    Specify the refusal text.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the exact message.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    rig.provider.error = ProviderUnavailable("down")
    with pytest.raises(TuneError) as caught:
        run_noise(rig.deps, plan, 2, lambda _: None)
    assert str(caught.value) == (
        "fewer than two baseline runs measured a response"
    )


def test_the_no_valid_corner_message_is_exact(tmp_path: Path) -> None:
    """
    Specify the refusal text of the worst-corner pick.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the exact message.
    :rtype: None
    """
    rig, plan = setup(tmp_path)
    centers = tuple(r for r in plan.runs if r.kind is RunKind.CENTER)
    with pytest.raises(TuneError) as caught:
        worst_corner(rig.deps, replace(plan, runs=centers))
    assert str(caught.value) == "no corner of the design can be run"


def test_an_invalid_corner_is_never_the_worst_corner(tmp_path: Path) -> None:
    """
    Specify that a corner that cannot run is skipped.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means that with a quantized V cache and
        flash attention off at (+1, +1), the all-high corner is not
        picked.
    :rtype: None
    """
    vcache = Factor(
        name="vcache",
        kind=FactorKind.CATEGORICAL,
        levels=(
            Level("f16", ("--cache-type-v f16",)),
            Level("q8", ("--cache-type-v q8_0",)),
        ),
    )
    flash = Factor(
        name="flash",
        kind=FactorKind.CATEGORICAL,
        levels=(
            Level("on", ("--flash-attn on",)),
            Level("off", ("--flash-attn off",)),
        ),
    )
    rig = make_rig(tmp_path, factors=(vcache, flash))
    plan = build_design(rig.deps.experiment)
    assert worst_corner(rig.deps, plan).coded != (1.0, 1.0)


def test_a_corner_with_an_unknown_cache_type_costs_nothing(
    tmp_path: Path,
) -> None:
    """
    Specify that a corner whose KV size is unknown costs zero.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means a corner of an unknown cache type
        loses to a corner whose estimate is under one MiB.
    :rtype: None
    """
    small = replace(CTX, low=256, high=512)
    cache = replace(
        KV,
        levels=(
            Level("f16", ("--cache-type-k f16", "--cache-type-v f16")),
            Level("odd", ("--cache-type-k odd", "--cache-type-v odd")),
        ),
    )
    rig = make_rig(tmp_path, header=HEADER, factors=(small, cache))
    plan = build_design(rig.deps.experiment)
    assert worst_corner(rig.deps, plan).coded == (1.0, -1.0)
