"""The confirmation plan: the best point and the baseline in one block.

`tune confirm` runs the chosen point three times beside the unchanged
setting, in one block of its own after the design's blocks (plan,
"Choose-the-best rule", 6). The runs continue the numbering of the design,
so they share `runs.csv` with it and a stopped confirmation resumes with
`remaining_runs` like any block.

The file is ordered constants, functions.
"""

from random import Random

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
