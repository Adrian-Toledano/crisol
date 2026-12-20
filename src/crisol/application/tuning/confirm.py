"""The confirmation plan: the best point and the baseline in one block.

`tune confirm` runs the chosen point three times beside the unchanged
setting, in one block of its own after the design's blocks (plan,
"Choose-the-best rule", 6). The runs continue the numbering of the design,
so they share `runs.csv` with it and a stopped confirmation resumes with
`remaining_runs` like any block. The quality guard (plan, Decisions 4)
turns the paired sign test of `bench eval compare` into a veto.

The file is ordered constants, functions.
"""

from collections.abc import Sequence
from random import Random

from crisol.application.evals.compare import compare_paired
from crisol.application.tuning.tools import GuardOutcome, TuneError
from crisol.domain.evals import EvalResult
from crisol.domain.tuning import Experiment
from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunKind

BEST_REPLICATES = 3
BASELINE_REPLICATES = 1


def confirmation_plan(
    experiment: Experiment, design: DesignPlan, best: tuple[float, ...]
) -> DesignPlan:
    """
    Plan the confirmation block.

    :param Experiment experiment: The experiment; its seed shuffles the
        order.
    :param DesignPlan design: The design that was run; the confirmation
        follows its last block and its last order.
    :param tuple[float, ...] best: The coded point to confirm, one value
        per factor.
    :returns: A plan with only the confirmation runs, in one block.
    :rtype: DesignPlan
    """
    block = design.blocks + 1
    first = max(run.order for run in design.runs) + 1
    kinds = shuffled_kinds(experiment.seed, block)
    runs = tuple(
        confirmation_run(first + index, block, kind, replicate, best)
        for index, (kind, replicate) in enumerate(kinds)
    )
    return DesignPlan(design.factor_names, runs, block, None, ())


def shuffled_kinds(seed: int, block: int) -> list[tuple[RunKind, int]]:
    """
    List the runs of the block in a seeded random order.

    :param int seed: The experiment seed.
    :param int block: The confirmation block number.
    :returns: (kind, replicate) pairs: the best point first, then the
        baseline, shuffled.
    :rtype: list[tuple[RunKind, int]]
    """
    members = [
        *((RunKind.BEST, n) for n in range(1, BEST_REPLICATES + 1)),
        *((RunKind.BASELINE, n) for n in range(1, BASELINE_REPLICATES + 1)),
    ]
    Random(f"{seed}:{block}:confirm").shuffle(members)
    return members


def confirmation_run(
    order: int,
    block: int,
    kind: RunKind,
    replicate: int,
    best: tuple[float, ...],
) -> PlannedRun:
    """
    Build one confirmation run.

    :param int order: The position in the whole experiment.
    :param int block: The confirmation block.
    :param RunKind kind: BEST or BASELINE.
    :param int replicate: The replicate of that kind, from 1.
    :param tuple[float, ...] best: The coded best point.
    :returns: The run; a baseline run is all zeros.
    :rtype: PlannedRun
    """
    coded = best if kind is RunKind.BEST else tuple(0.0 for _ in best)
    return PlannedRun(order, block, 0, kind, replicate, coded)


def quality_guard(
    suite: str,
    baseline: Sequence[EvalResult],
    candidate: Sequence[EvalResult],
) -> GuardOutcome:
    """
    Judge the candidate's eval results against the baseline's.

    The candidate is a loss only when the exact two-sided sign test is
    below 0.05 and the baseline got more items right than the candidate.
    A distinguishable gain is not a veto.

    :param str suite: The eval suite both runs used.
    :param Sequence[EvalResult] baseline: The unchanged setting's results.
    :param Sequence[EvalResult] candidate: The chosen point's results.
    :returns: The counts, the p-value and whether it is a loss.
    :rtype: GuardOutcome
    :raises TuneError: If no item is shared or an id repeats.
    """
    try:
        paired = compare_paired(baseline, candidate)
    except ValueError as error:
        raise TuneError(f"cannot compare the eval runs: {error}") from error
    if paired.n == 0:
        raise TuneError("the eval runs share no items to compare")
    differing = paired.only_a + paired.only_b
    loss = paired.distinguishable and paired.only_a > paired.only_b
    return GuardOutcome(
        suite=suite,
        items=paired.n,
        better=paired.only_b,
        worse=paired.only_a,
        p_value=paired.p_value if differing else None,
        loss=loss,
    )
