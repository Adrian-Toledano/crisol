"""The choose service: runs to the best point and the Pareto (Phase 7).

`choose_experiment` is the callable behind `crisol tune choose`. It fits
the objective and every limited response, applies the rule of
`choose_best` to the corners that can be run, and lists the best measured
point and the Pareto front next to the model's answer. It writes nothing.

The file is ordered functions only.
"""

from pathlib import Path

from crisol.application.tuning.checks import invalid_reasons
from crisol.application.tuning.choose import choose_best
from crisol.application.tuning.decode import decode_run
from crisol.application.tuning.design import build_design
from crisol.application.tuning.fit import fitted_runs
from crisol.application.tuning.measured import (
    best_measured,
    measured_points,
    pareto_front,
    response_mean,
)
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    load_experiment_file,
    read_records,
)
from crisol.application.tuning.report_service import analyse, count_used
from crisol.application.tuning.tools import (
    ChooseReport,
    ResponseAnalysis,
    TuneError,
)
from crisol.domain.tuning import Comparator, Experiment, Goal, RunSetting
from crisol.domain.tuning_runs import (
    Choice,
    ChoiceOutcome,
    DesignPlan,
    RunKind,
    RunRecord,
)


def choose_experiment(source: ExperimentSource, path: Path) -> ChooseReport:
    """
    Choose the best setting of an experiment from its recorded runs.

    :param ExperimentSource source: The loader and the results root.
    :param Path path: The experiment file.
    :returns: The conclusion, the baseline, the measured best, the Pareto
        front and the setting of the chosen point.
    :rtype: ChooseReport
    :raises TuneError: If the file or `runs.csv` cannot be used, there are
        no usable runs or baseline runs, or a needed response has no data.
    """
    experiment = load_experiment_file(source, path)
    records = list(read_records(source, experiment))
    if count_used(records) == 0:
        raise TuneError("no usable runs yet: run `crisol tune run` first")
    plan = build_design(experiment)
    baseline = baseline_means(experiment, records)
    analyses = needed_analyses(experiment, plan, records)
    choice = choose_best(
        models=tuple(item.model for item in analyses),
        factor_names=plan.factor_names,
        objective=experiment.objective,
        corners=valid_corners(experiment, plan),
        baseline_coded=baseline_point(records),
        baseline_value=dict(baseline)[experiment.objective.response],
        curvature=tuple(a.curvature for a in analyses if a.curvature),
        residuals=tuple(a.residuals for a in analyses if a.residuals),
    )
    return report_of(experiment, records, baseline, choice, plan)


def report_of(
    experiment: Experiment,
    records: list[RunRecord],
    baseline: tuple[tuple[str, float], ...],
    choice: Choice,
    plan: DesignPlan,
) -> ChooseReport:
    """
    Add the measured view to the model's conclusion.

    :param Experiment experiment: The experiment.
    :param list[RunRecord] records: The recorded runs.
    :param tuple[tuple[str, float], ...] baseline: The baseline means.
    :param Choice choice: The conclusion of `choose_best`.
    :param DesignPlan plan: The design, for the factor names.
    :returns: The report.
    :rtype: ChooseReport
    """
    objective = experiment.objective
    points = measured_points(tuple(records), objective.limits)
    return ChooseReport(
        experiment=experiment.name,
        choice=choice,
        baseline=baseline,
        pareto=pareto_front(points, pareto_goals(experiment)),
        best_measured=best_measured(points, objective),
        setting=chosen_setting(experiment, choice),
        factor_names=plan.factor_names,
        responses=experiment.responses,
    )


def chosen_setting(
    experiment: Experiment, choice: Choice
) -> RunSetting | None:
    """
    Decode the chosen candidate to flags and context.

    :param Experiment experiment: The experiment.
    :param Choice choice: The conclusion.
    :returns: The setting, or None when nothing was chosen.
    :rtype: RunSetting | None
    """
    if choice.outcome is not ChoiceOutcome.BEST or choice.candidate is None:
        return None
    return decode_run(experiment, choice.candidate.coded)


def baseline_means(
    experiment: Experiment, records: list[RunRecord]
) -> tuple[tuple[str, float], ...]:
    """
    Average each response over the usable baseline runs.

    :param Experiment experiment: The experiment.
    :param list[RunRecord] records: The recorded runs.
    :returns: (response, mean) in response order, for the responses the
        baseline measured.
    :rtype: tuple[tuple[str, float], ...]
    :raises TuneError: If there is no baseline run or it lacks the
        objective response.
    """
    runs = baseline_runs(records)
    means = []
    for name in experiment.responses:
        mean = response_mean(runs, name)
        if mean is not None:
            means.append((name, mean))
    if experiment.objective.response not in dict(means):
        raise TuneError(
            "no baseline runs measured "
            f"{experiment.objective.response}: record the baseline first"
        )
    return tuple(means)


def baseline_runs(records: list[RunRecord]) -> tuple[RunRecord, ...]:
    """
    Pick the usable baseline runs.

    :param list[RunRecord] records: The recorded runs.
    :returns: The baseline runs that the fit may use, in file order.
    :rtype: tuple[RunRecord, ...]
    """
    return tuple(
        record
        for record in records
        if record.usable and record.planned.kind is RunKind.BASELINE
    )


def baseline_point(records: list[RunRecord]) -> tuple[float, ...]:
    """
    Give the coded point of the baseline.

    :param list[RunRecord] records: The recorded runs, with at least one
        usable baseline run.
    :returns: The coded point of the first baseline run.
    :rtype: tuple[float, ...]
    """
    return baseline_runs(records)[0].planned.coded


def needed_analyses(
    experiment: Experiment, plan: DesignPlan, records: list[RunRecord]
) -> tuple[ResponseAnalysis, ...]:
    """
    Analyse the objective and every limited response.

    :param Experiment experiment: The experiment.
    :param DesignPlan plan: Its design.
    :param list[RunRecord] records: The recorded runs.
    :returns: One analysis per needed response, objective first.
    :rtype: tuple[ResponseAnalysis, ...]
    :raises TuneError: If a needed response has no data or cannot be
        fitted.
    """
    objective = experiment.objective
    limited = [limit.response for limit in objective.limits]
    names = list(dict.fromkeys([objective.response, *limited]))
    for name in names:
        if not fitted_runs(records, name):
            raise TuneError(f"no run measured {name}: it cannot be modeled")
    return tuple(analyse(experiment, plan, records, name) for name in names)


def valid_corners(
    experiment: Experiment, plan: DesignPlan
) -> tuple[tuple[float, ...], ...]:
    """
    List the corners of the design that can be run.

    :param Experiment experiment: The experiment.
    :param DesignPlan plan: Its design.
    :returns: The distinct corner points in run order, without those whose
        settings cannot all be true at once.
    :rtype: tuple[tuple[float, ...], ...]
    """
    corners = dict.fromkeys(
        run.coded
        for run in sorted(plan.runs, key=lambda r: r.order)
        if run.kind is RunKind.CORNER
    )
    return tuple(
        coded
        for coded in corners
        if not invalid_reasons(decode_run(experiment, coded))
    )


def pareto_goals(experiment: Experiment) -> tuple[tuple[str, Goal], ...]:
    """
    Name the responses of the Pareto listing and their direction.

    :param Experiment experiment: The experiment.
    :returns: The objective, then each limited response; a `<=` limit
        means lower is better, a `>=` limit higher.
    :rtype: tuple[tuple[str, Goal], ...]
    """
    objective = experiment.objective
    goals = {objective.response: objective.goal}
    for limit in objective.limits:
        better = (
            Goal.MINIMIZE
            if limit.comparator is Comparator.LE
            else Goal.MAXIMIZE
        )
        goals.setdefault(limit.response, better)
    return tuple(goals.items())
