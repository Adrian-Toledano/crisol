"""The confirm service: the best point beside the baseline, then the guard.

`confirm_experiment` is the callable behind `crisol tune confirm`. It takes
the best point of `tune choose`, runs it three times and the baseline once
in one block of its own, runs the quality guard (a short `bench eval` of
both settings on the same items), judges the lot with `confirm_verdict`
and saves the result for `tune apply`. It never writes a preset.

The file is ordered constants, then functions.
"""

from dataclasses import replace
from pathlib import Path

from crisol.application.evals.runner import EvalRunner
from crisol.application.tuning.block_runner import run_block
from crisol.application.tuning.checks import estimate_minutes
from crisol.application.tuning.choose_service import choose_experiment
from crisol.application.tuning.confirm import (
    confirmation_plan,
    quality_guard,
)
from crisol.application.tuning.confirm_store import save_confirmation
from crisol.application.tuning.design import build_design
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    load_experiment_file,
    read_records,
    results_dir,
)
from crisol.application.tuning.resume import remaining_runs
from crisol.application.tuning.run_one import (
    RunDeps,
    setting_of,
    wait_for_reload,
)
from crisol.application.tuning.scratch_preset import apply_setting
from crisol.application.tuning.store import RunStoreError
from crisol.application.tuning.tools import (
    ConfirmReport,
    GuardOutcome,
    ProgressFn,
    RunEstimate,
    StopReason,
    TuneError,
)
from crisol.application.tuning.tune_parts import (
    TuneParts,
    deps_for,
    remove_scratch,
)
from crisol.application.tuning.verdict import confirm_verdict
from crisol.domain.errors import ProviderError
from crisol.domain.evals import EvalItem, EvalResult
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    DesignPlan,
    RunKind,
    RunRecord,
)

GUARD_SECONDS_PER_ITEM = 20.0
SECONDS_PER_MINUTE = 60.0
NOTHING_TO_CONFIRM = {
    ChoiceOutcome.NO_GAIN: "no distinguishable gain over the baseline",
    ChoiceOutcome.NONE_FEASIBLE: "no candidate meets every limit",
}


def estimate_confirmation(parts: TuneParts, path: Path) -> RunEstimate:
    """
    Count the runs and minutes of the confirmation.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The confirmation runs still to do, with the time of the
        guard added; the block is the confirmation block.
    :rtype: RunEstimate
    :raises TuneError: If there is nothing to confirm or a file cannot be
        used.
    """
    experiment, candidate = best_candidate(parts, path)
    plan = plan_confirmation(parts, experiment, candidate)
    records = read_records(parts.source, experiment)
    pending = len(remaining_runs(plan, records, plan.blocks))
    guard_s = guard_seconds(experiment)
    minutes = estimate_minutes(experiment, pending) + guard_s / (
        SECONDS_PER_MINUTE
    )
    return RunEstimate(pending, minutes, plan.blocks)


def plan_confirmation(
    parts: TuneParts, experiment: Experiment, candidate: Candidate
) -> DesignPlan:
    """
    Plan the confirmation block, numbered after every recorded run.

    The noise runs sit in `runs.csv` after the design's runs; if the
    confirmation reused their numbers, resume would think it was done.
    The confirmation's own records are left out of the count, so the plan
    keeps its numbers and a second call resumes the block.

    :param TuneParts parts: Gives the recorded runs.
    :param Experiment experiment: The experiment.
    :param Candidate candidate: The best point.
    :returns: The confirmation plan.
    :rtype: DesignPlan
    :raises TuneError: If `runs.csv` cannot be read.
    """
    design = build_design(experiment)
    recorded = tuple(
        record.planned
        for record in read_records(parts.source, experiment)
        if record.planned.block <= design.blocks
    )
    after_all = replace(design, runs=(*design.runs, *recorded))
    return confirmation_plan(experiment, after_all, candidate.coded)


def guard_seconds(experiment: Experiment) -> float:
    """
    Estimate the time of the guard: two entries of N items.

    :param Experiment experiment: The experiment.
    :returns: Seconds.
    :rtype: float
    """
    return 2 * experiment.guard.items * GUARD_SECONDS_PER_ITEM


def confirm_experiment(
    parts: TuneParts, path: Path, on_progress: ProgressFn
) -> ConfirmReport:
    """
    Run the confirmation block and the guard, judge and save them.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param ProgressFn on_progress: Called with each recorded run.
    :returns: The verdict, the confirmation runs and the guard outcome.
    :rtype: ConfirmReport
    :raises TuneError: If there is nothing to confirm, the block was
        interrupted, or a file or the server fails.
    """
    experiment, candidate, choice = chosen_point(parts, path)
    plan = plan_confirmation(parts, experiment, candidate)
    deps = deps_for(parts, experiment)
    try:
        records = run_confirmation(parts, deps, plan, on_progress)
        guard = run_guard(parts, deps, plan)
    except (RunStoreError, OSError, ProviderError) as error:
        raise TuneError(str(error)) from error
    finally:
        remove_scratch(deps)
    chosen = (candidate, choice.noise_bar)
    return judge(parts.source, experiment, plan, (records, guard), chosen)


def best_candidate(
    parts: TuneParts, path: Path
) -> tuple[Experiment, Candidate]:
    """
    Load the experiment and its best candidate.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The experiment and the candidate `tune choose` proposes.
    :rtype: tuple[Experiment, Candidate]
    :raises TuneError: If there is nothing to confirm.
    """
    experiment, candidate, _ = chosen_point(parts, path)
    return experiment, candidate


def chosen_point(
    parts: TuneParts, path: Path
) -> tuple[Experiment, Candidate, Choice]:
    """
    Load the experiment and the conclusion of `tune choose`.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The experiment, the best candidate and the choice.
    :rtype: tuple[Experiment, Candidate, Choice]
    :raises TuneError: If the choice is not a best point.
    """
    experiment = load_experiment_file(parts.source, path)
    report = choose_experiment(parts.source, path)
    choice = report.choice
    if choice.outcome is not ChoiceOutcome.BEST or choice.candidate is None:
        reason = NOTHING_TO_CONFIRM[choice.outcome]
        raise TuneError(f"nothing to confirm: {reason}")
    return experiment, choice.candidate, choice


def run_confirmation(
    parts: TuneParts,
    deps: RunDeps,
    plan: DesignPlan,
    on_progress: ProgressFn,
) -> tuple[RunRecord, ...]:
    """
    Run the confirmation block and read its records.

    :param TuneParts parts: The parts.
    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The confirmation plan.
    :param ProgressFn on_progress: Called with each recorded run.
    :returns: The records of the confirmation block.
    :rtype: tuple[RunRecord, ...]
    :raises TuneError: If the block did not finish.
    :raises RunStoreError: If the results folder is another experiment's.
    :raises OSError: If a file cannot be written.
    """
    result = run_block(deps, plan, plan.blocks, None, on_progress)
    if result.stopped_by is not StopReason.FINISHED:
        raise TuneError(
            f"the confirmation stopped with {result.remaining} runs left; "
            "run `crisol tune confirm` again to resume"
        )
    records = read_records(parts.source, deps.experiment)
    return tuple(r for r in records if r.planned.block == plan.blocks)


def run_guard(
    parts: TuneParts,
    deps: RunDeps,
    plan: DesignPlan,
) -> GuardOutcome:
    """
    Score the baseline and the best point on the same eval items.

    :param TuneParts parts: Gives the eval items.
    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The confirmation plan, for its two settings.
    :returns: The paired sign test outcome.
    :rtype: GuardOutcome
    :raises TuneError: If a setting cannot be applied or the items cannot
        be compared.
    :raises ProviderError: If the server fails.
    """
    experiment = deps.experiment
    guard = experiment.guard
    items = parts.guard_items(guard.suite, guard.items)
    think = None if guard.think else False
    runner = EvalRunner(deps.provider, deps.runtime, think=think)
    first = {run.kind: run for run in plan.runs}
    base_setting = setting_of(experiment, first[RunKind.BASELINE])
    best_setting = setting_of(experiment, first[RunKind.BEST])
    baseline = score(deps, runner, items, base_setting)
    scored = score(deps, runner, items, best_setting)
    return quality_guard(guard.suite, baseline, scored)


def score(
    deps: RunDeps,
    runner: EvalRunner,
    items: tuple[EvalItem, ...],
    setting: RunSetting,
) -> list[EvalResult]:
    """
    Apply a setting, wait for the server to run it and score the items.

    :param RunDeps deps: What a run needs.
    :param EvalRunner runner: The eval runner.
    :param tuple[EvalItem, ...] items: The items.
    :param RunSetting setting: The setting to apply.
    :returns: One result per item.
    :rtype: list[EvalResult]
    :raises TuneError: If the setting cannot be applied or picked up.
    :raises ProviderError: If the server fails.
    """
    deps.runtime.unload_all()
    scratch = apply_setting(deps.edit, deps.experiment.model, setting)
    wait_for_reload(deps, scratch, setting)
    return runner.run(str(scratch), items)


def judge(
    source: ExperimentSource,
    experiment: Experiment,
    plan: DesignPlan,
    outcome: tuple[tuple[RunRecord, ...], GuardOutcome],
    chosen: tuple[Candidate, float | None],
) -> ConfirmReport:
    """
    Apply the verdict rules, save the result and build the report.

    :param ExperimentSource source: Where the results live.
    :param Experiment experiment: The experiment.
    :param DesignPlan plan: The confirmation plan.
    :param tuple[tuple[RunRecord, ...], GuardOutcome] outcome: The
        confirmation records and the guard outcome.
    :param tuple[Candidate, float | None] chosen: The candidate that was
        confirmed and the noise bar of the choice.
    :returns: The report.
    :rtype: ConfirmReport
    :raises TuneError: If the confirmation cannot be saved.
    """
    records, guard = outcome
    candidate, noise_bar = chosen
    verdict = confirm_verdict(
        experiment.objective,
        candidate.predictions,
        tuple(r for r in records if r.planned.kind is RunKind.BEST),
        tuple(r for r in records if r.planned.kind is RunKind.BASELINE),
        noise_bar,
        guard.loss,
    )
    try:
        save_confirmation(
            results_dir(source, experiment), plan.blocks, verdict, guard
        )
    except OSError as error:
        raise TuneError(f"cannot save the confirmation: {error}") from error
    return ConfirmReport(verdict, records, guard)
