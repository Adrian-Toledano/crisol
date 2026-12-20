"""The repeatability run and the worst-corner feasibility run.

`run_noise` runs the unchanged baseline several times, restarting the
server for each (`run_one` unloads first), and reports how much every
response varies when nothing changes. It only runs what is missing: the
baseline runs already in `runs.csv` count, so a stopped noise run resumes.
`run_feasibility` runs the corner most likely not to fit (the biggest KV
estimate among the valid corners) once, so a design that cannot load fails
in one run and not in the middle of a block. That run is the design's own
planned run, so it is stored as such and resume does not repeat it.

Baseline runs are numbered after every run of the design so they never
look like a design run to the resume logic.

Ctrl-C is not caught here: the run in progress is not recorded, the runs
before it are, and the caller reports what it has.

The file is ordered constants, then functions.
"""

from crisol.application.tuning.checks import invalid_reasons
from crisol.application.tuning.decode import decode_run
from crisol.application.tuning.repeatability import repeatability
from crisol.application.tuning.run_one import (
    RunDeps,
    kv_estimate_mb,
    run_one,
)
from crisol.application.tuning.store import read_runs
from crisol.application.tuning.tools import (
    NoiseReport,
    ProgressFn,
    TuneError,
)
from crisol.domain.tuning_runs import (
    DesignPlan,
    PlannedRun,
    Repeatability,
    RunKind,
    RunRecord,
)

MIN_NOISE_RUNS = 2


def run_noise(
    deps: RunDeps,
    plan: DesignPlan,
    runs: int,
    on_progress: ProgressFn,
) -> NoiseReport:
    """
    Run the baseline until `runs` usable baseline runs exist, then report.

    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The design, for the run numbers and the size
        the smallest visible effect is computed for.
    :param int runs: How many usable baseline runs to have, 2 or more.
    :param ProgressFn on_progress: Called with each new record.
    :returns: The spread of each response that at least two runs
        measured.
    :rtype: NoiseReport
    :raises ValueError: If `runs` is below 2.
    :raises TuneError: If fewer than two baseline runs measured anything.
    :raises RunStoreError: If the results folder belongs to another
        experiment.
    :raises OSError: If a results file cannot be written.
    """
    if runs < MIN_NOISE_RUNS:
        raise ValueError("runs must be at least 2")
    records = list(read_runs(deps.runs_path, deps.experiment))
    missing = max(runs - usable_baselines(records), 0)
    for _ in range(missing):
        planned = baseline_run(plan, records)
        record = run_one(deps, planned)
        records.append(record)
        on_progress(record)
    return noise_report(deps, plan, records)


def usable_baselines(records: list[RunRecord]) -> int:
    """
    Count the usable baseline runs.

    :param list[RunRecord] records: The runs in the file.
    :returns: How many are OK baseline runs.
    :rtype: int
    """
    return sum(
        1
        for record in records
        if record.planned.kind is RunKind.BASELINE and record.usable
    )


def baseline_run(plan: DesignPlan, records: list[RunRecord]) -> PlannedRun:
    """
    Plan the next baseline run, numbered after every other run.

    :param DesignPlan plan: The design.
    :param list[RunRecord] records: The runs in the file.
    :returns: A baseline run in block 1 with a new order.
    :rtype: PlannedRun
    """
    orders = [run.order for run in plan.runs]
    orders += [record.planned.order for record in records]
    baselines = sum(1 for r in records if r.planned.kind is RunKind.BASELINE)
    return PlannedRun(
        order=max(orders) + 1,
        block=1,
        std_order=0,
        kind=RunKind.BASELINE,
        replicate=baselines + 1,
        coded=tuple(0.0 for _ in plan.factor_names),
    )


def noise_report(
    deps: RunDeps, plan: DesignPlan, records: list[RunRecord]
) -> NoiseReport:
    """
    Summarize the baseline runs, response by response.

    :param RunDeps deps: Holds the response names.
    :param DesignPlan plan: The design, for its size.
    :param list[RunRecord] records: Every run in the file.
    :returns: The report.
    :rtype: NoiseReport
    :raises TuneError: If no response has two baseline measurements.
    """
    found: list[Repeatability] = []
    for name in deps.experiment.responses:
        try:
            found.append(repeatability(records, name, len(plan.runs)))
        except ValueError:
            continue
    if not found:
        raise TuneError("fewer than two baseline runs measured a response")
    return NoiseReport(tuple(found), usable_baselines(records))


def run_feasibility(deps: RunDeps, plan: DesignPlan) -> RunRecord:
    """
    Run the worst corner once and record it.

    :param RunDeps deps: What a run needs.
    :param DesignPlan plan: The design.
    :returns: The record; a FAILED one means the design cannot run there.
    :rtype: RunRecord
    :raises TuneError: If every corner of the design is invalid.
    :raises RunStoreError: If the results folder belongs to another
        experiment.
    :raises OSError: If a results file cannot be written.
    """
    return run_one(deps, worst_corner(deps, plan))


def worst_corner(deps: RunDeps, plan: DesignPlan) -> PlannedRun:
    """
    Pick the valid corner that asks the most of the card.

    The biggest KV estimate wins; without a GGUF header, or on a tie, the
    corner with the most factors at their high level wins. Among equal
    corners the first in plan order is taken.

    :param RunDeps deps: Holds the experiment and the GGUF header.
    :param DesignPlan plan: The design.
    :returns: The planned corner run.
    :rtype: PlannedRun
    :raises TuneError: If no corner is valid.
    """
    corners = [
        run
        for run in plan.runs
        if run.kind is RunKind.CORNER and not corner_invalid(deps, run)
    ]
    if not corners:
        raise TuneError("no corner of the design can be run")
    return max(corners, key=lambda run: corner_cost(deps, run))


def corner_invalid(deps: RunDeps, run: PlannedRun) -> bool:
    """
    Tell whether a corner's settings cannot all be true at once.

    :param RunDeps deps: Holds the experiment.
    :param PlannedRun run: The corner.
    :returns: True when `checks` finds a reason.
    :rtype: bool
    """
    return bool(invalid_reasons(decode_run(deps.experiment, run.coded)))


def corner_cost(deps: RunDeps, run: PlannedRun) -> tuple[float, float]:
    """
    Score how demanding a corner is.

    :param RunDeps deps: Holds the experiment and the header.
    :param PlannedRun run: The corner.
    :returns: (KV estimate in MiB or 0, sum of the coded values).
    :rtype: tuple[float, float]
    """
    setting = decode_run(deps.experiment, run.coded)
    kv_mb = kv_estimate_mb(deps, setting) or 0.0
    return kv_mb, sum(run.coded)
