"""Test helpers for the run store tests: an experiment and its records.

The file is ordered constants, then functions.
"""

from dataclasses import replace
from datetime import UTC, datetime

from crisol.domain.tuning import (
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Guard,
    Level,
    Measurement,
    Objective,
    RunSetting,
)
from crisol.domain.tuning_runs import (
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
CTX = Factor(
    name="ctx",
    kind=FactorKind.NUMERIC,
    key="context_length",
    low=2048,
    high=8192,
)
KV = Factor(
    name="kv_type",
    kind=FactorKind.CATEGORICAL,
    levels=(
        Level("f16", ("--cache-type-k f16", "--cache-type-v f16")),
        Level("q8_0", ("--cache-type-k q8_0", "--cache-type-v q8_0")),
    ),
)
CLEAN_START = StartState(45.0, False, 0, False)


def make_experiment(**changes: object) -> Experiment:
    """
    Build a valid experiment, with some fields replaced.

    :param object changes: Fields to replace on the valid base.
    :returns: The experiment.
    :rtype: Experiment
    """
    base = Experiment(
        name="ctx-kv",
        model="qwen3-1.7b-q8_0",
        task="chat",
        seed=7,
        factors=(CTX, KV),
        responses=("gen_tps", "vram_used_mb"),
        objective=Objective("gen_tps", Goal.MAXIMIZE),
        design=Design(DesignType.FULL),
        measurement=Measurement(case="long"),
        guard=Guard("ifeval"),
        file_hash="a" * 64,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def make_planned(order: int = 1, block: int = 1) -> PlannedRun:
    """
    Build a corner run with two coded values.

    :param int order: The run order.
    :param int block: The block.
    :returns: The planned run.
    :rtype: PlannedRun
    """
    return PlannedRun(order, block, order, RunKind.CORNER, 1, (-1.0, 1.0))


def make_record(
    order: int = 1,
    status: RunStatus = RunStatus.OK,
    block: int = 1,
) -> RunRecord:
    """
    Build a measured run; a failed one has no responses and a reason.

    :param int order: The run order.
    :param RunStatus status: How the run ended.
    :param int block: The block.
    :returns: The record.
    :rtype: RunRecord
    """
    failed = status is RunStatus.FAILED
    return RunRecord(
        planned=make_planned(order, block),
        status=status,
        setting=RunSetting(
            ("--cache-type-k q8_0", "--cache-type-v q8_0"), 2048
        ),
        responses=() if failed else (("gen_tps", 41.5),),
        start=CLEAN_START,
        server_build="b4000",
        started_at=NOW,
        duration_s=12.5,
        error="server exited" if failed else "",
    )
