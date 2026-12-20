"""Tests for the report service: runs to effects, curvature, residuals.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.design import build_design
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    results_dir,
)
from crisol.application.tuning.report_service import report_experiment
from crisol.application.tuning.store import append_run
from crisol.application.tuning.tools import AnalysisReport, TuneError
from crisol.domain.tuning import Design, DesignType, Experiment, RunSetting
from crisol.domain.tuning_runs import (
    PlannedRun,
    RunRecord,
    RunStatus,
)
from tests.unit.application.tuning.store_support import (
    CLEAN_START,
    NOW,
    make_experiment,
)

FILE = Path("exp.yaml")


def record_of(planned: PlannedRun, status: RunStatus) -> RunRecord:
    """
    Build a record whose speed depends on the coded point.

    :param PlannedRun planned: The planned run.
    :param RunStatus status: How the run ended.
    :returns: The record; a failed one has no responses.
    :rtype: RunRecord
    """
    first, second = planned.coded
    speed = 50 + 5 * first - 2 * second + 0.01 * planned.order
    failed = status is RunStatus.FAILED
    pairs = (("gen_tps", speed), ("vram_used_mb", 4000 + 100 * first))
    return RunRecord(
        planned=planned,
        status=status,
        setting=RunSetting(flags=()),
        responses=() if failed else pairs,
        start=CLEAN_START,
        server_build="b1",
        started_at=NOW,
        duration_s=1.0,
        error="boom" if failed else "",
    )


def fill(
    root: Path,
    experiment: Experiment,
    failed: tuple[int, ...] = (),
    count: int | None = None,
) -> ExperimentSource:
    """
    Write a results file for the whole design and build a source.

    :param Path root: The results root.
    :param Experiment experiment: The experiment.
    :param tuple[int, ...] failed: Run orders recorded as failed.
    :param int | None count: Only the first runs, or None for all.
    :returns: The source whose loader returns the experiment.
    :rtype: ExperimentSource
    """
    source = ExperimentSource(lambda _: experiment, root)
    path = results_dir(source, experiment) / "runs.csv"
    for planned in build_design(experiment).runs[:count]:
        status = RunStatus.FAILED if planned.order in failed else RunStatus.OK
        append_run(path, experiment, record_of(planned, status))
    return source


def report_of(
    root: Path,
    experiment: Experiment,
    failed: tuple[int, ...] = (),
    count: int | None = None,
) -> AnalysisReport:
    """
    Fill the results and run the service.

    :param Path root: The results root.
    :param Experiment experiment: The experiment.
    :param tuple[int, ...] failed: Run orders recorded as failed.
    :param int | None count: Only the first runs, or None for all.
    :returns: The report.
    :rtype: AnalysisReport
    """
    source = fill(root, experiment, failed, count)
    return report_experiment(source, FILE)


def test_one_analysis_per_response(tmp_path: Path) -> None:
    """
    Every listed response gets a fitted model, in file order.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means two analyses named after the responses
        and a full design with no resolution.
    :rtype: None
    """
    report = report_of(tmp_path, make_experiment())

    names = [item.model.response for item in report.analyses]
    assert names == ["gen_tps", "vram_used_mb"]
    assert report.experiment == "ctx-kv"
    assert report.resolution is None


def test_counts_used_and_excluded_runs(tmp_path: Path) -> None:
    """
    Failed runs are left out of the fit and counted.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means 10 runs with one failed give 9 used and
        1 excluded.
    :rtype: None
    """
    report = report_of(tmp_path, make_experiment(), failed=(3,))

    assert report.runs_used == 9
    assert report.runs_excluded == 1
    assert any("excluded" in note for note in report.notes)


def test_curvature_is_tested_with_center_points(tmp_path: Path) -> None:
    """
    With center runs the curvature test is present; with none it is not.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means present for the default design and None
        for a design without centers.
    :rtype: None
    """
    plain = replace(Design(DesignType.FULL), center_points=0)

    with_centers = report_of(tmp_path / "a", make_experiment())
    without = report_of(tmp_path / "b", make_experiment(design=plain))

    assert with_centers.analyses[0].curvature is not None
    assert without.analyses[0].curvature is None


def test_categorical_factor_makes_curvature_approximate(
    tmp_path: Path,
) -> None:
    """
    A categorical factor marks the test approximate and says so.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the flag is set and a note mentions it.
    :rtype: None
    """
    report = report_of(tmp_path, make_experiment())

    curvature = report.analyses[0].curvature
    assert curvature is not None
    assert curvature.approximate
    assert any("approximate" in note for note in report.notes)


def test_residuals_are_listed_against_run_order(tmp_path: Path) -> None:
    """
    The residuals of each response cover the runs that were fitted.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means 10 points in run order.
    :rtype: None
    """
    report = report_of(tmp_path, make_experiment())

    residuals = report.analyses[0].residuals
    assert residuals is not None
    orders = [order for order, _ in residuals.points]
    assert orders == sorted(orders)
    assert len(orders) == 10


def test_no_runs_is_a_tune_error(tmp_path: Path) -> None:
    """
    Without a single usable run the report says to run first.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a `TuneError` that mentions `tune run`.
    :rtype: None
    """
    source = ExperimentSource(lambda _: make_experiment(), tmp_path)

    with pytest.raises(TuneError, match="tune run"):
        report_experiment(source, FILE)


def test_response_without_data_is_skipped_with_a_note(
    tmp_path: Path,
) -> None:
    """
    A response no run measured is left out and named in a note.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the other response is still analysed.
    :rtype: None
    """
    experiment = make_experiment(
        responses=("gen_tps", "vram_used_mb", "ttft_s")
    )

    report = report_of(tmp_path, experiment)

    assert len(report.analyses) == 2
    assert any("ttft_s" in note for note in report.notes)
