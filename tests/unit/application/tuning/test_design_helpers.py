"""Shared builders for the design tests (no tests of its own)."""

from dataclasses import replace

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
    Scale,
)

F16 = Level("f16", ("--cache-type-k f16", "--cache-type-v f16"))
Q8 = Level("q8_0", ("--cache-type-k q8_0", "--cache-type-v q8_0"))
CTX = Factor(
    name="ctx",
    kind=FactorKind.NUMERIC,
    key="context_length",
    low=2048,
    high=8192,
    scale=Scale.LOG,
)
BATCH = Factor(
    name="batch",
    kind=FactorKind.NUMERIC,
    flag="--batch-size",
    low=256,
    high=2048,
    scale=Scale.LOG,
)
KV = Factor(name="kv_type", kind=FactorKind.CATEGORICAL, levels=(F16, Q8))


def numeric(name: str, low: float = 1, high: float = 3) -> Factor:
    """
    Build a linear numeric factor on a made-up flag.

    :param str name: The factor name.
    :param float low: The low level.
    :param float high: The high level.
    :returns: The factor.
    :rtype: Factor
    """
    return Factor(
        name=name,
        kind=FactorKind.NUMERIC,
        flag=f"--{name}",
        low=low,
        high=high,
    )


def make_experiment(
    factors: tuple[Factor, ...] = (CTX, BATCH, KV),
    design: Design | None = None,
    **changes: object,
) -> Experiment:
    """
    Build a valid experiment, with some fields replaced.

    :param tuple[Factor, ...] factors: The factors.
    :param Design | None design: The design, or a full one with 2
        center points and 2 replicates.
    :param object changes: Other fields to replace.
    :returns: The experiment.
    :rtype: Experiment
    """
    base = Experiment(
        name="ctx-kv-batch",
        model="qwen3-1.7b-q8_0",
        task="chat",
        seed=7,
        factors=factors,
        responses=("gen_tps",),
        objective=Objective("gen_tps", Goal.MAXIMIZE),
        design=design or Design(DesignType.FULL, 2, 2),
        measurement=Measurement(case="long"),
        guard=Guard("ifeval"),
        file_hash="a" * 64,
    )
    return replace(base, **changes)  # type: ignore[arg-type]
