"""The report service: runs to effects, curvature and residuals (Phase 7).

`report_experiment` is the callable behind `crisol tune report`. It reads
the recorded runs and, for each response, fits the straight-line model,
tests the curvature with the center runs and lists the residuals against
run order. It writes nothing.

The file is ordered functions only.
"""

from pathlib import Path

from crisol.application.tuning.design import build_design
from crisol.application.tuning.error import curvature_test, pure_error
from crisol.application.tuning.fit import (
    FITTED_KINDS,
    fit_linear,
    fit_model,
    fitted_runs,
)
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    load_experiment_file,
    read_records,
)
from crisol.application.tuning.residuals import residuals_against_order
from crisol.application.tuning.tools import (
    AnalysisReport,
    ResponseAnalysis,
    TuneError,
)
from crisol.domain.tuning import Experiment, FactorKind
from crisol.domain.tuning_runs import DesignPlan, RunRecord


def report_experiment(source: ExperimentSource, path: Path) -> AnalysisReport:
    """
    Analyse the recorded runs of an experiment.

    :param ExperimentSource source: The loader and the results root.
    :param Path path: The experiment file.
    :returns: One analysis per response that has data, the run counts and
        the notes.
    :rtype: AnalysisReport
    :raises TuneError: If the file or `runs.csv` cannot be used, no run is
        usable yet, or a model cannot be fitted.
    """
    experiment = load_experiment_file(source, path)
    records = list(read_records(source, experiment))
    used = count_used(records)
    if used == 0:
        raise TuneError("no usable runs yet: run `crisol tune run` first")
    plan = build_design(experiment)
    analyses = []
    notes = []
    for name in experiment.responses:
        if not fitted_runs(records, name):
            notes.append(f"no run measured {name}: it is not analysed")
            continue
        analyses.append(analyse(experiment, plan, records, name))
    excluded = count_excluded(records)
    notes += run_notes(analyses, excluded)
    return AnalysisReport(
        experiment=experiment.name,
        resolution=plan.resolution,
        runs_used=used,
        runs_excluded=excluded,
        analyses=tuple(analyses),
        notes=tuple(notes),
    )


def count_used(records: list[RunRecord]) -> int:
    """
    Count the runs the fit can use.

    :param list[RunRecord] records: The recorded runs.
    :returns: Usable corner and center runs.
    :rtype: int
    """
    return sum(
        1 for r in records if r.usable and r.planned.kind in FITTED_KINDS
    )


def count_excluded(records: list[RunRecord]) -> int:
    """
    Count the failed and dirty runs.

    :param list[RunRecord] records: The recorded runs.
    :returns: Runs that are not usable.
    :rtype: int
    """
    return sum(1 for record in records if not record.usable)


def analyse(
    experiment: Experiment,
    plan: DesignPlan,
    records: list[RunRecord],
    response: str,
) -> ResponseAnalysis:
    """
    Fit one response and run its two checks.

    :param Experiment experiment: The experiment.
    :param DesignPlan plan: Its design.
    :param list[RunRecord] records: The recorded runs.
    :param str response: A response with at least one fitted run.
    :returns: The model, the curvature test and the residuals.
    :rtype: ResponseAnalysis
    :raises TuneError: If the model cannot be fitted.
    """
    try:
        detail = fit_linear(plan, records, response)
        model = fit_model(plan, records, response)
    except ValueError as error:
        raise TuneError(f"cannot fit {response}: {error}") from error
    used = list(detail.used)
    categorical = any(
        factor.kind is FactorKind.CATEGORICAL for factor in experiment.factors
    )
    curvature = curvature_test(
        used, response, pure_error(used, response), categorical
    )
    return ResponseAnalysis(
        model=model,
        curvature=curvature,
        residuals=residuals_against_order(detail),
    )


def run_notes(analyses: list[ResponseAnalysis], excluded: int) -> list[str]:
    """
    Write the notes that go with the analyses.

    :param list[ResponseAnalysis] analyses: The analyses.
    :param int excluded: How many runs were left out.
    :returns: Notes on excluded runs, approximate curvature and drift.
    :rtype: list[str]
    """
    notes = []
    if excluded:
        notes.append(f"{excluded} failed or dirty runs were excluded")
    for item in analyses:
        name = item.model.response
        if item.curvature is not None and item.curvature.approximate:
            notes.append(
                f"curvature of {name} is approximate: a categorical "
                "factor makes the centers differ"
            )
        if item.residuals is not None and item.residuals.drift:
            notes.append(
                f"drift with run order in {name}: the GPU may have "
                "warmed up during the experiment"
            )
    return notes
