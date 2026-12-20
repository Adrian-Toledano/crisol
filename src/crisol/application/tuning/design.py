"""Build the design of an experiment (Phase 7, ADR-0035).

`build_design` turns an `Experiment` into a `DesignPlan`: the corners of the
factor box in standard order, repeated once per replicate, plus center
points. All values are coded: -1 low, +1 high, 0 the numeric center.
"""

from dataclasses import dataclass
from random import Random

from crisol.application.tuning.fractions import (
    HIGH,
    LOW,
    Fraction,
    build_fraction,
    corner_rows,
)
from crisol.domain.tuning import DesignType, Experiment, FactorKind
from crisol.domain.tuning_runs import DesignPlan, PlannedRun, RunKind

CENTER = 0.0


@dataclass(frozen=True, slots=True)
class Draft:
    """
    A run before it has an order or a block.

    :ivar RunKind kind: Corner or center.
    :ivar int std_order: The corner's row in standard order, 0 for a
        center.
    :ivar int replicate: The replicate it belongs to, 1 or more.
    :ivar tuple[float, ...] coded: One coded value per factor.
    """

    kind: RunKind
    std_order: int
    replicate: int
    coded: tuple[float, ...]


def build_design(experiment: Experiment) -> DesignPlan:
    """
    Build the full factorial design of an experiment.

    :param Experiment experiment: The validated experiment.
    :returns: The plan: corners per replicate, then the center points.
    :rtype: DesignPlan
    """
    fraction = fraction_of(experiment)
    rows = fraction.rows if fraction else corner_rows(len(experiment.factors))
    drafts = corner_drafts(rows, experiment.design.replicates)
    drafts += center_drafts(experiment)
    blocks = experiment.design.replicates
    return DesignPlan(
        factor_names=experiment.factor_names,
        runs=number_runs(randomize(drafts, blocks, experiment.seed)),
        blocks=blocks,
        resolution=fraction.resolution if fraction else None,
        aliases=fraction.aliases if fraction else (),
    )


def fraction_of(experiment: Experiment) -> Fraction | None:
    """
    Build the fraction when the design asks for one.

    :param Experiment experiment: The experiment.
    :returns: The fraction, or None for a full design.
    :rtype: Fraction | None
    :raises ValueError: If the fraction cannot be built.
    """
    if experiment.design.type is not DesignType.FRACTION:
        return None
    count = len(experiment.factors)
    return build_fraction(count, experiment.design.generators)


def corner_drafts(
    rows: tuple[tuple[float, ...], ...], replicates: int
) -> list[Draft]:
    """
    Repeat the corner rows once per replicate.

    :param tuple[tuple[float, ...], ...] rows: The corners.
    :param int replicates: How many times, 1 or more.
    :returns: The drafts, replicate by replicate.
    :rtype: list[Draft]
    """
    return [
        Draft(RunKind.CORNER, std_order, replicate, row)
        for replicate in range(1, replicates + 1)
        for std_order, row in enumerate(rows, start=1)
    ]


def center_drafts(experiment: Experiment) -> list[Draft]:
    """
    Make the center points, one replicate each in turn.

    :param Experiment experiment: The experiment.
    :returns: One draft per center point.
    :rtype: list[Draft]
    """
    replicates = experiment.design.replicates
    return [
        Draft(
            RunKind.CENTER,
            0,
            index % replicates + 1,
            center_coded(experiment, index),
        )
        for index in range(experiment.design.center_points)
    ]


def center_coded(experiment: Experiment, index: int) -> tuple[float, ...]:
    """
    Code one center point.

    A numeric factor is 0. A categorical factor has no center, so its
    level cycles with the index: low, high, low, ...

    :param Experiment experiment: The experiment.
    :param int index: The center point, counted from 0.
    :returns: One value per factor.
    :rtype: tuple[float, ...]
    """
    cycled = HIGH if index % 2 else LOW
    return tuple(
        CENTER if factor.kind is FactorKind.NUMERIC else cycled
        for factor in experiment.factors
    )


def randomize(drafts: list[Draft], blocks: int, seed: int) -> list[Draft]:
    """
    Shuffle the runs inside each block, block after block.

    A block is a replicate. Each block has its own generator, seeded from
    the experiment seed and the block number, so the plan does not change
    when another block is added.

    :param list[Draft] drafts: The runs, replicate by replicate.
    :param int blocks: How many blocks (replicates).
    :param int seed: The experiment seed.
    :returns: The runs, block 1 first, each block shuffled.
    :rtype: list[Draft]
    """
    ordered: list[Draft] = []
    for block in range(1, blocks + 1):
        members = [d for d in drafts if d.replicate == block]
        Random(f"{seed}:{block}").shuffle(members)
        ordered += members
    return ordered


def number_runs(drafts: list[Draft]) -> tuple[PlannedRun, ...]:
    """
    Give each draft its order and its block.

    :param list[Draft] drafts: The runs in execution order.
    :returns: The planned runs, ordered from 1; the block is the
        replicate.
    :rtype: tuple[PlannedRun, ...]
    """
    return tuple(
        PlannedRun(
            order=order,
            block=draft.replicate,
            std_order=draft.std_order,
            kind=draft.kind,
            replicate=draft.replicate,
            coded=draft.coded,
        )
        for order, draft in enumerate(drafts, start=1)
    )
