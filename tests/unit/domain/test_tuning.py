"""Tests for the tuning entities (factor, level, objective, experiment).

The file is ordered constants, helpers, then tests.
"""

from dataclasses import FrozenInstanceError, replace

import pytest

from crisol.domain.tuning import (
    Comparator,
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Guard,
    Level,
    Limit,
    Measurement,
    NoiseClass,
    Objective,
    Response,
    RunSetting,
    Scale,
    Source,
    Summary,
)

F16 = Level("f16", ("--cache-type-k f16", "--cache-type-v f16"))
Q8 = Level("q8_0", ("--cache-type-k q8_0", "--cache-type-v q8_0"))
BATCH = Factor(
    name="batch",
    kind=FactorKind.NUMERIC,
    flag="--batch-size",
    low=256,
    high=2048,
    scale=Scale.LOG,
)
CTX = Factor(
    name="ctx",
    kind=FactorKind.NUMERIC,
    key="context_length",
    low=2048,
    high=8192,
)
KV = Factor(name="kv_type", kind=FactorKind.CATEGORICAL, levels=(F16, Q8))
OBJECTIVE = Objective(
    "gen_tps", Goal.MAXIMIZE, (Limit("vram_used_mb", Comparator.LE, 7000),)
)


def make_experiment(**changes: object) -> Experiment:
    """
    Build a valid experiment, with some fields replaced.

    :param object changes: Fields to replace on the valid base.
    :returns: The experiment.
    :rtype: Experiment
    """
    base = Experiment(
        name="ctx-kv-batch",
        model="qwen3-1.7b-q8_0",
        task="chat",
        seed=7,
        factors=(CTX, BATCH, KV),
        responses=("gen_tps", "vram_used_mb"),
        objective=OBJECTIVE,
        design=Design(DesignType.FULL, center_points=2, replicates=2),
        measurement=Measurement(case="long"),
        guard=Guard("ifeval"),
        file_hash="a" * 64,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_valid_factors_keep_their_fields() -> None:
    """
    A numeric and a categorical factor store what they were given.

    :returns: None. A pass means kind, target, range and levels are kept.
    :rtype: None
    """
    assert (BATCH.flag, BATCH.low, BATCH.high, BATCH.scale) == (
        "--batch-size",
        256,
        2048,
        Scale.LOG,
    )
    assert KV.levels == (F16, Q8)


def test_entities_are_frozen() -> None:
    """
    A factor cannot be changed after it is built.

    :returns: None. A pass means assigning a field raises.
    :rtype: None
    """
    with pytest.raises(FrozenInstanceError):
        BATCH.low = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"name": "two words"}, "name"),
        ({"low": 2048, "high": 2048}, "high"),
        ({"low": None}, "low"),
        ({"low": 0}, "low"),
        ({"flag": None}, "flag"),
        ({"key": "context_length"}, "flag"),
        ({"flag": "batch-size"}, "flag"),
        ({"levels": (F16, Q8)}, "levels"),
    ],
)
def test_numeric_factor_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A numeric factor with a bad name, range, target or levels is refused.

    :param dict changes: Fields to replace on a valid log-scale factor.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(BATCH, **changes)  # type: ignore[arg-type]


def test_numeric_context_key_must_be_known() -> None:
    """
    A numeric factor key other than `context_length` is refused.

    :returns: None. A pass means ValueError names the field `key`.
    :rtype: None
    """
    with pytest.raises(ValueError, match="key"):
        replace(CTX, key="ttl")


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"levels": (F16,)}, "levels"),
        ({"levels": (F16, F16)}, "levels"),
        ({"low": 1.0, "high": 2.0}, "low"),
        ({"flag": "--x"}, "flag"),
    ],
)
def test_categorical_factor_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A categorical factor needs two distinct levels and no numeric fields.

    :param dict changes: Fields to replace on a valid factor.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(KV, **changes)  # type: ignore[arg-type]


def test_level_rejects_blank_name_and_blank_flag() -> None:
    """
    A level needs a name and no blank flag line.

    :returns: None. A pass means both mistakes raise ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="name"):
        Level(" ", ())
    with pytest.raises(ValueError, match="flags"):
        Level("x", (" ",))


def test_limit_and_objective_validate() -> None:
    """
    A limit needs a response name, and an objective too.

    :returns: None. A pass means blank names raise ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="response"):
        Limit(" ", Comparator.LE, 1.0)
    with pytest.raises(ValueError, match="response"):
        Objective(" ", Goal.MINIMIZE)


def test_objective_defaults_to_no_limits() -> None:
    """
    An objective without limits has an empty limits tuple.

    :returns: None. A pass means `limits` is `()`.
    :rtype: None
    """
    assert Objective("gen_tps", Goal.MAXIMIZE).limits == ()


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"center_points": -1}, "center_points"),
        ({"replicates": 0}, "replicates"),
        ({"block": "day"}, "block"),
    ],
)
def test_design_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A design with negative centers, no replicate or an unknown block is
    refused.

    :param dict changes: Fields to replace on a valid design.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(Design(DesignType.FULL), **changes)  # type: ignore[arg-type]


def test_design_defaults_follow_the_plan() -> None:
    """
    The default design has 2 center points, 2 replicates, blocks by
    replicate and no generators.

    :returns: None. A pass means the defaults match the plan.
    :rtype: None
    """
    design = Design(DesignType.FRACTION)
    assert (design.center_points, design.replicates) == (2, 2)
    assert (design.block, design.generators) == ("replicate", ())


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"case": " "}, "case"),
        ({"max_tokens": 0}, "max_tokens"),
        ({"requests": 0}, "requests"),
        ({"warmup_requests": -1}, "warmup_requests"),
        ({"sample_every_s": 0.0}, "sample_every_s"),
        ({"cooldown_gpu_temp_c": 0.0}, "cooldown_gpu_temp_c"),
        ({"cooldown_timeout_s": -1.0}, "cooldown_timeout_s"),
        ({"abort_if_foreign_gpu_mb_over": -1}, "abort_if_foreign"),
        ({"block_minutes": 0}, "block_minutes"),
    ],
)
def test_measurement_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    Each measurement field has a floor and a blank case is refused.

    :param dict changes: Fields to replace on a valid measurement.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(Measurement(case="long"), **changes)  # type: ignore[arg-type]


def test_measurement_defaults_follow_the_plan() -> None:
    """
    The defaults are the ones the user accepted on 2026-12-19.

    :returns: None. A pass means all nine defaults match the plan.
    :rtype: None
    """
    m = Measurement(case="long")
    assert (m.max_tokens, m.requests, m.warmup_requests) == (512, 3, 1)
    assert (m.sample_every_s, m.cooldown_gpu_temp_c) == (0.25, 55.0)
    assert (m.cooldown_timeout_s, m.block_minutes) == (120.0, 20)
    assert m.abort_if_foreign_gpu_mb_over == 300


def test_guard_defaults_and_validation() -> None:
    """
    A guard defaults to 20 items, the sign test and no thinking, and
    refuses an unknown suite or test.

    :returns: None. A pass means the defaults hold and bad values raise.
    :rtype: None
    """
    guard = Guard("ifeval")
    assert (guard.items, guard.test, guard.think) == (20, "sign", False)
    with pytest.raises(ValueError, match="suite"):
        Guard("mmlu")
    with pytest.raises(ValueError, match="test"):
        Guard("ifeval", test="t")
    with pytest.raises(ValueError, match="items"):
        Guard("ifeval", items=0)


def test_run_setting_rejects_blank_flag_and_small_context() -> None:
    """
    A run setting refuses a blank flag and a context below 1.

    :returns: None. A pass means both raise ValueError naming the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="flags"):
        RunSetting(flags=(" ",))
    with pytest.raises(ValueError, match="context_length"):
        RunSetting(flags=(), context_length=0)


def test_experiment_valid_keeps_fields() -> None:
    """
    A valid experiment stores its parts and has no baseline by default.

    :returns: None. A pass means the fields are kept and `baseline` is
        None.
    :rtype: None
    """
    experiment = make_experiment()
    assert experiment.factors == (CTX, BATCH, KV)
    assert experiment.baseline is None
    assert experiment.factor_names == ("ctx", "batch", "kv_type")


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"name": " "}, "name"),
        ({"model": " "}, "model"),
        ({"task": " "}, "task"),
        ({"factors": ()}, "factors"),
        ({"factors": (CTX, CTX)}, "factors"),
        ({"responses": ()}, "responses"),
        ({"responses": ("vram_used_mb",)}, "objective"),
        ({"responses": ("gen_tps",)}, "limit"),
        ({"responses": ("gen_tps", "gen_tps")}, "responses"),
        ({"file_hash": ""}, "file_hash"),
    ],
)
def test_experiment_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    Blank names, no or repeated factors, and objective or limit responses
    that are not listed are refused.

    :param dict changes: Fields to replace on a valid experiment.
    :param str field: Text the message must hold.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        make_experiment(**changes)


def test_response_validates_name_and_label() -> None:
    """
    A response needs an identifier name and a label.

    :returns: None. A pass means a valid response is kept and bad ones
        raise ValueError naming the field.
    :rtype: None
    """
    args = (Goal.MAXIMIZE, Source.REQUEST, NoiseClass.LOW, Summary.MEDIAN)
    assert Response("gen_tps", "Generation", "tok/s", *args).unit == "tok/s"
    with pytest.raises(ValueError, match="name"):
        Response("gen tps", "Generation", "tok/s", *args)
    with pytest.raises(ValueError, match="label"):
        Response("gen_tps", " ", "tok/s", *args)
