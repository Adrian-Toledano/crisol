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
from crisol.application.tuning.store import read_runs
from crisol.application.tuning.tools import TuneError
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.tuning import Measurement
from crisol.domain.tuning_runs import DesignPlan, RunKind, RunRecord, RunStatus
from tests.unit.application.tuning.runner_support import (
    HEADER,
    Rig,
    make_rig,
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
    with pytest.raises(ValueError, match="at least 2"):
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
