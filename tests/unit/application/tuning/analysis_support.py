"""Builders shared by the analysis tests (effects, fit, error, residuals).

Not a test module: it holds helpers that make run records and design plans
from plain numbers. The file is ordered constants, then functions.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import product

from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    AliasGroup,
    DesignPlan,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

START = StartState(
    gpu_temp_c=40.0, throttled=False, foreign_gpu_mb=0, dirty=False
)
WHEN = datetime(2026, 12, 19, tzinfo=UTC)


def corners(k: int) -> list[tuple[float, ...]]:
    """
    List the corners of a two-level box, first factor varying fastest.

    :param int k: The number of factors.
    :returns: Every +-1 vector of length `k` in standard order.
    :rtype: list[tuple[float, ...]]
    """
    rows = [tuple(float(v) for v in row) for row in product((-1, 1), repeat=k)]
    return [tuple(reversed(row)) for row in rows]


def make_record(
    order: int,
    coded: tuple[float, ...],
    value: float | None,
    block: int = 1,
    kind: RunKind = RunKind.CORNER,
    status: RunStatus = RunStatus.OK,
    response: str = "tps",
) -> RunRecord:
    """
    Build one run record with one response value.

    :param int order: The run order.
    :param tuple[float, ...] coded: The coded point.
    :param float | None value: The response value, or None for none.
    :param int block: The block.
    :param RunKind kind: The kind of run.
    :param RunStatus status: How the run ended.
    :param str response: The response name.
    :returns: The record.
    :rtype: RunRecord
    """
    planned = PlannedRun(
        order=order,
        block=block,
        std_order=order if kind is RunKind.CORNER else 0,
        kind=kind,
        replicate=block,
        coded=coded,
    )
    pairs = () if value is None else ((response, value),)
    return RunRecord(
        planned=planned,
        status=status,
        setting=RunSetting(flags=()),
        responses=pairs,
        start=START,
        server_build="b1",
        started_at=WHEN,
        duration_s=1.0,
        error="boom" if status is RunStatus.FAILED else "",
    )


def make_records(
    points: Sequence[tuple[float, ...]],
    values: list[float],
    block: int = 1,
) -> list[RunRecord]:
    """
    Build corner records in order from points and values.

    :param Sequence[tuple[float, ...]] points: The coded points.
    :param list[float] values: One value per point.
    :param int block: The block of every record.
    :returns: The records, ordered 1 to n.
    :rtype: list[RunRecord]
    """
    return [
        make_record(i + 1, point, value, block)
        for i, (point, value) in enumerate(zip(points, values, strict=True))
    ]


def make_plan(
    names: tuple[str, ...],
    records: list[RunRecord],
    blocks: int = 1,
    aliases: tuple[AliasGroup, ...] = (),
    resolution: int | None = None,
) -> DesignPlan:
    """
    Build a design plan that holds the planned runs of some records.

    :param tuple[str, ...] names: The factor names.
    :param list[RunRecord] records: Records whose planned runs are used.
    :param int blocks: The number of blocks.
    :param tuple[AliasGroup, ...] aliases: The alias groups.
    :param int | None resolution: The resolution.
    :returns: The plan.
    :rtype: DesignPlan
    """
    return DesignPlan(
        factor_names=names,
        runs=tuple(r.planned for r in records),
        blocks=blocks,
        resolution=resolution,
        aliases=aliases,
    )
