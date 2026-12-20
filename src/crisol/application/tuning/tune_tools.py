"""Join the tuning pieces into the `TuneTools` bundle (Phase 7).

`bootstrap.py` builds the adapters and hands them over as `TuneParts`;
`build_tools` turns them into the callables the `crisol tune` commands
call. This module holds the plan, run and noise tools; the confirmation
and the apply have their own modules.

A run that changes settings leaves the scratch preset in `models.yaml`;
every tool that ran something removes it before it returns, so a normal
end leaves no trace and only a crash does (`tune plan` reports that).

The file is ordered constants, then functions.
"""

from dataclasses import replace
from pathlib import Path

from crisol.application.tuning.apply_service import (
    apply_confirmed,
    preview_apply,
)
from crisol.application.tuning.block_runner import run_block
from crisol.application.tuning.checks import estimate_minutes
from crisol.application.tuning.choose_service import choose_experiment
from crisol.application.tuning.confirm_service import (
    confirm_experiment,
    estimate_confirmation,
)
from crisol.application.tuning.design import build_design
from crisol.application.tuning.noise_run import (
    run_feasibility,
    run_noise,
    usable_baselines,
    worst_corner,
)
from crisol.application.tuning.plan_service import (
    load_experiment_file,
    plan_experiment,
    read_records,
)
from crisol.application.tuning.report_service import report_experiment
from crisol.application.tuning.resume import remaining_runs
from crisol.application.tuning.run_one import RunDeps
from crisol.application.tuning.scratch_preset import find_leftovers
from crisol.application.tuning.store import RunStoreError
from crisol.application.tuning.tools import (
    BlockResult,
    NoiseReport,
    PlanReport,
    ProgressFn,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.application.tuning.tune_parts import (
    TuneParts,
    deps_for,
    remove_scratch,
)
from crisol.config.settings import ConfigError
from crisol.domain.tuning_runs import DesignPlan, RunRecord, RunStatus

NOISE_RUNS = 5


def build_tools(parts: TuneParts) -> TuneTools:
    """
    Build the bundle from the parts.

    :param TuneParts parts: The loader, the run dependencies and the file
        work.
    :returns: The tools; each raises `TuneError` for a problem a person
        can act on.
    :rtype: TuneTools
    """
    source = parts.source
    return TuneTools(
        plan=lambda path: plan_tool(parts, path),
        estimate_run=lambda path, block: estimate_block(parts, path, block),
        run_block=lambda path, block, minutes, progress: run_block_tool(
            parts, path, block, minutes, progress
        ),
        estimate_noise=lambda path: estimate_noise(parts, path),
        run_noise=lambda path, progress: run_noise_tool(parts, path, progress),
        report=lambda path: report_experiment(source, path),
        choose=lambda path: choose_experiment(source, path),
        estimate_confirm=lambda path: estimate_confirmation(parts, path),
        confirm=lambda path, progress: confirm_experiment(
            parts, path, progress
        ),
        apply_preview=lambda path, name: preview_apply(parts, path, name),
        apply=lambda path, name: apply_confirmed(parts, path, name),
    )


def plan_tool(parts: TuneParts, path: Path) -> PlanReport:
    """
    Describe the design of an experiment file.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The plan report.
    :rtype: PlanReport
    :raises TuneError: If the file or `runs.csv` cannot be used.
    """

    def leftover() -> str | None:
        try:
            found = find_leftovers(parts.named_edit)
        except (ConfigError, OSError):
            return None
        return found[0] if found else None

    return plan_experiment(parts.source, leftover, path)


def estimate_block(
    parts: TuneParts, path: Path, block: int | None
) -> RunEstimate:
    """
    Count the runs and minutes of one block.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param int | None block: The block, or None for the next one with
        runs left.
    :returns: The estimate; zero runs when nothing is left (the block is
        None then if no block was named).
    :rtype: RunEstimate
    :raises TuneError: If the file or `runs.csv` cannot be used.
    """
    experiment = load_experiment_file(parts.source, path)
    plan = build_design(experiment)
    records = read_records(parts.source, experiment)
    chosen = block if block is not None else next_block(plan, records)
    if chosen is None:
        return RunEstimate(0, 0.0, None)
    count = len(remaining_runs(plan, records, chosen))
    minutes = estimate_minutes(experiment, count)
    return RunEstimate(count, minutes, chosen, experiment.responses)


def next_block(plan: DesignPlan, records: tuple[RunRecord, ...]) -> int | None:
    """
    Find the first block that still has runs to do.

    :param DesignPlan plan: The design.
    :param tuple[RunRecord, ...] records: The runs already recorded.
    :returns: The block number, or None when every block is done.
    :rtype: int | None
    """
    for block in range(1, plan.blocks + 1):
        if remaining_runs(plan, records, block):
            return block
    return None


def run_block_tool(
    parts: TuneParts,
    path: Path,
    block: int | None,
    max_minutes: float | None,
    on_progress: ProgressFn,
) -> BlockResult:
    """
    Run one block, resuming, and remove the scratch preset after.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param int | None block: The block, or None for the next one.
    :param float | None max_minutes: The time budget, or None.
    :param ProgressFn on_progress: Called with each recorded run.
    :returns: What the call did.
    :rtype: BlockResult
    :raises TuneError: If every block is done or a file cannot be used.
    """
    experiment = load_experiment_file(parts.source, path)
    plan = build_design(experiment)
    records = read_records(parts.source, experiment)
    chosen = block if block is not None else next_block(plan, records)
    if chosen is None:
        raise TuneError(
            "every block is done: run `crisol tune report` for the analysis"
        )
    deps = deps_for(parts, experiment)
    try:
        first = check_worst_corner(deps, plan, records, on_progress)
        result = run_block(deps, plan, chosen, max_minutes, on_progress)
        return replace(result, feasibility=first)
    except (RunStoreError, OSError) as error:
        raise TuneError(str(error)) from error
    finally:
        remove_scratch(deps)


def check_worst_corner(
    deps: RunDeps,
    plan: DesignPlan,
    records: tuple[RunRecord, ...],
    on_progress: ProgressFn,
) -> RunRecord | None:
    """
    Run the worst corner first when it has no record yet.

    A corner that cannot load then fails in one run, not in the middle of
    a block. The run is the design's own, so resume does not repeat it.

    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The design.
    :param tuple[RunRecord, ...] records: The runs already recorded.
    :param ProgressFn on_progress: Called with the record.
    :returns: The record, or None when the corner already has one.
    :rtype: RunRecord | None
    :raises TuneError: If no corner can be run, or the corner failed (the
        message names the cause).
    :raises RunStoreError: If the results folder is another experiment's.
    :raises OSError: If a file cannot be written.
    """
    worst = worst_corner(deps, plan)
    if worst.order in {record.planned.order for record in records}:
        return None
    record = run_feasibility(deps, plan)
    on_progress(record)
    if record.status is RunStatus.FAILED:
        raise TuneError(
            f"the worst corner of the design (run {record.planned.order}) "
            f"could not run: {record.error}. It is recorded; run the same "
            "command to go on without it, or change the design."
        )
    return record


def estimate_noise(parts: TuneParts, path: Path) -> RunEstimate:
    """
    Count the baseline runs the noise run still needs.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The missing runs and their minutes.
    :rtype: RunEstimate
    :raises TuneError: If the file or `runs.csv` cannot be used.
    """
    experiment = load_experiment_file(parts.source, path)
    records = list(read_records(parts.source, experiment))
    missing = max(NOISE_RUNS - usable_baselines(records), 0)
    minutes = estimate_minutes(experiment, missing)
    return RunEstimate(missing, minutes, None, experiment.responses)


def run_noise_tool(
    parts: TuneParts, path: Path, on_progress: ProgressFn
) -> NoiseReport:
    """
    Run the baseline repeatedly and report its spread.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param ProgressFn on_progress: Called with each recorded run.
    :returns: The spread of each response.
    :rtype: NoiseReport
    :raises TuneError: If the file cannot be used or too few runs
        measured anything.
    """
    experiment = load_experiment_file(parts.source, path)
    plan = build_design(experiment)
    deps = deps_for(parts, experiment)
    try:
        report = run_noise(deps, plan, NOISE_RUNS, on_progress)
        return replace(report, responses=experiment.responses)
    except (RunStoreError, OSError) as error:
        raise TuneError(str(error)) from error
    finally:
        remove_scratch(deps)
