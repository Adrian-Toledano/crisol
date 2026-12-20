"""Tests for the report service: runs to effects, curvature, residuals.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning import report_service
from crisol.application.tuning.design import build_design
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    results_dir,
)
from crisol.application.tuning.report_service import (
    count_used,
    report_experiment,
    run_notes,
)
from crisol.application.tuning.store import append_run
from crisol.application.tuning.tools import (
    AnalysisReport,
    ResponseAnalysis,
    TuneError,
)
from crisol.domain.tuning import (
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
    RunSetting,
)
from crisol.domain.tuning_runs import (
    CurvatureTest,
    FittedModel,
    PlannedRun,
    Residuals,
    RunKind,
    RunRecord,
    RunStatus,
)
from tests.unit.application.tuning.store_support import (
    CLEAN_START,
    NOW,
    make_experiment,
)

SPEED = Factor(
    name="threads",
    kind=FactorKind.NUMERIC,
    flag="--threads",
    low=2,
    high=8,
)
THIRD = Factor(
    name="batch",
    kind=FactorKind.NUMERIC,
    flag="--batch-size",
    low=256,
    high=2048,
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
    first, second = planned.coded[:2]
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


def test_the_loader_receives_the_given_path(tmp_path: Path) -> None:
    """
    Pass the experiment file path on to the loader.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the loader saw exactly the path given.
    :rtype: None
    """
    experiment = make_experiment()
    seen: list[Path] = []

    def load(path: Path) -> Experiment:
        """
        Record the path and return the fixed experiment.

        :param Path path: The file.
        :returns: The experiment.
        :rtype: Experiment
        """
        seen.append(path)
        return experiment

    fill(tmp_path, experiment)
    report_experiment(ExperimentSource(load, tmp_path), FILE)

    assert seen == [FILE]


def test_the_no_runs_message_says_what_to_do(tmp_path: Path) -> None:
    """
    Spell out the refusal when nothing is usable.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the exact message.
    :rtype: None
    """
    source = ExperimentSource(lambda _: make_experiment(), tmp_path)

    with pytest.raises(TuneError) as caught:
        report_experiment(source, FILE)

    assert str(caught.value) == (
        "no usable runs yet: run `crisol tune run` first"
    )


def test_a_response_without_data_does_not_stop_the_later_ones(
    tmp_path: Path,
) -> None:
    """
    Keep analysing the responses that come after one with no data.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a missing first response is noted and the
        two measured ones are analysed.
    :rtype: None
    """
    experiment = make_experiment(
        responses=("ttft_s", "gen_tps", "vram_used_mb")
    )

    report = report_of(tmp_path, experiment)

    names = [item.model.response for item in report.analyses]
    assert names == ["gen_tps", "vram_used_mb"]
    assert "no run measured ttft_s: it is not analysed" in report.notes


def test_a_fraction_reports_its_resolution(tmp_path: Path) -> None:
    """
    Carry the design resolution into the report.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a half-fraction of three factors reports
        resolution 3.
    :rtype: None
    """
    experiment = make_experiment(
        factors=(*make_experiment().factors, THIRD),
        design=Design(DesignType.FRACTION),
    )

    report = report_of(tmp_path, experiment)

    assert report.resolution == build_design(experiment).resolution
    assert report.resolution is not None


def test_a_model_that_cannot_be_fitted_is_a_tune_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Name the response whose model failed.

    :param Path tmp_path: A temporary folder.
    :param pytest.MonkeyPatch monkeypatch: Makes the fit fail.
    :returns: None. A pass means a `ValueError` from the fit becomes a
        `TuneError` that starts with `cannot fit gen_tps:` and keeps the
        reason.
    :rtype: None
    """

    def refuse(*_: object) -> object:
        """
        Fail like a singular fit does.

        :param object _: Ignored.
        :returns: Never returns.
        :rtype: object
        :raises ValueError: Always.
        """
        raise ValueError("the matrix is singular")

    monkeypatch.setattr(report_service, "fit_linear", refuse)
    source = fill(tmp_path, make_experiment())

    with pytest.raises(TuneError) as caught:
        report_experiment(source, FILE)

    assert str(caught.value) == ("cannot fit gen_tps: the matrix is singular")
    assert isinstance(caught.value.__cause__, ValueError)


def test_numeric_factors_make_an_exact_curvature_test(
    tmp_path: Path,
) -> None:
    """
    Mark the curvature approximate only with a categorical factor.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means two numeric factors give an exact test
        and no note about approximation.
    :rtype: None
    """
    experiment = make_experiment(factors=(make_experiment().factors[0], SPEED))

    report = report_of(tmp_path, experiment)

    curvature = report.analyses[0].curvature
    assert curvature is not None
    assert curvature.approximate is False
    assert not any("approximate" in note for note in report.notes)


def test_the_curvature_test_uses_the_pure_error_of_its_response(
    tmp_path: Path,
) -> None:
    """
    Give the curvature test the spread of the replicates it judges.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the center runs differ slightly, so the
        test has a t ratio.
    :rtype: None
    """
    report = report_of(tmp_path, make_experiment())

    curvature = report.analyses[0].curvature
    assert curvature is not None
    assert curvature.t_ratio is not None


def test_only_corner_and_center_runs_are_counted_as_used() -> None:
    """
    Leave out the kinds the fit never uses.

    :returns: None. A pass means a usable baseline run is not counted
        while a usable corner and a usable center are.
    :rtype: None
    """
    corner = record_of(
        PlannedRun(1, 1, 0, RunKind.CORNER, 1, (1.0, 1.0)), RunStatus.OK
    )
    center = record_of(
        PlannedRun(2, 1, 0, RunKind.CENTER, 1, (0.0, 0.0)), RunStatus.OK
    )
    baseline = record_of(
        PlannedRun(3, 1, 0, RunKind.BASELINE, 1, (0.0, 0.0)), RunStatus.OK
    )
    best = record_of(
        PlannedRun(4, 1, 0, RunKind.BEST, 1, (1.0, 1.0)), RunStatus.OK
    )

    assert count_used([corner, center, baseline, best]) == 2


def analysis_of(
    approximate: bool | None, drift: bool | None
) -> ResponseAnalysis:
    """
    Build an analysis of `gen_tps` with the given flags.

    :param bool | None approximate: The curvature flag, or None for no
        curvature test.
    :param bool | None drift: The drift flag, or None for no residuals.
    :returns: The analysis.
    :rtype: ResponseAnalysis
    """
    model = FittedModel("gen_tps", (), None, 0, 0, 0, None)
    curvature = (
        None
        if approximate is None
        else CurvatureTest("gen_tps", 1.0, 1.0, 0.0, None, False, approximate)
    )
    residuals = None if drift is None else Residuals("gen_tps", (), 0.0, drift)
    return ResponseAnalysis(model, curvature, residuals)


def test_notes_are_written_when_curvature_is_approximate_and_drifting() -> (
    None
):
    """
    Spell out both notes for a flagged analysis.

    :returns: None. A pass means the exact lines, in that order.
    :rtype: None
    """
    notes = run_notes([analysis_of(True, True)], 0)

    assert notes == [
        "curvature of gen_tps is approximate: a categorical factor makes "
        "the centers differ",
        "drift with run order in gen_tps: the GPU may have warmed up "
        "during the experiment",
    ]


def test_unflagged_or_missing_checks_write_no_notes() -> None:
    """
    Stay quiet when nothing is flagged or the check did not run.

    :returns: None. A pass means present-but-unflagged and absent checks
        give no notes, and the excluded count gives its line.
    :rtype: None
    """
    quiet = [analysis_of(False, False), analysis_of(None, None)]

    assert run_notes(quiet, 0) == []
    assert run_notes(quiet, 3) == ["3 failed or dirty runs were excluded"]


def test_each_flag_alone_writes_only_its_own_note() -> None:
    """
    Keep the curvature note and the drift note independent.

    :returns: None. A pass means approximate-only and drift-only analyses
        give one note each.
    :rtype: None
    """
    only_curvature = run_notes([analysis_of(True, False)], 0)
    only_drift = run_notes([analysis_of(False, True)], 0)
    drift_without_curvature = run_notes([analysis_of(None, True)], 0)

    assert len(only_curvature) == 1
    assert "approximate" in only_curvature[0]
    assert len(only_drift) == 1
    assert only_drift[0].startswith("drift with run order")
    assert len(drift_without_curvature) == 1
