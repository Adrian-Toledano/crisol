"""Tests that pin the exact messages and edges of the tuning entities.

The file is ordered constants, helpers, then tests.
"""

from collections.abc import Callable
from dataclasses import replace

import pytest

from crisol.domain.tuning import (
    Comparator,
    Design,
    DesignType,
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
from tests.unit.domain.test_tuning import (
    BATCH,
    F16,
    Q8,
    make_experiment,
)

type Build = Callable[[], object]

NUMERIC = FactorKind.NUMERIC
CATEGORICAL = FactorKind.CATEGORICAL
RESPONSE = Response(
    "gen_tps",
    "Generation speed",
    "tok/s",
    Goal.MAXIMIZE,
    Source.REQUEST,
    NoiseClass.LOW,
    Summary.MEDIAN,
)

REJECTED: tuple[tuple[Build, str], ...] = (
    (lambda: Level(" ", ("--a 1",)), "name must not be blank"),
    (lambda: Level("a", (" ",)), "flags must not hold a blank line"),
    (
        lambda: Factor("1x", NUMERIC, 1, 2, flag="--a"),
        "name must be an identifier",
    ),
    (
        lambda: Factor("a", NUMERIC, 1, 2, flag="--a", levels=(F16, Q8)),
        "levels are for a categorical factor",
    ),
    (
        lambda: Factor("a", NUMERIC, 1, 2),
        "flag or key: set exactly one",
    ),
    (
        lambda: Factor("a", NUMERIC, 1, 2, flag="a"),
        "flag must start with a dash",
    ),
    (
        lambda: Factor("a", NUMERIC, None, 2, flag="--a"),
        "low is required",
    ),
    (
        lambda: Factor("a", NUMERIC, 0, 2, flag="--a", scale=Scale.LOG),
        "low must be above zero on a log scale",
    ),
    (
        lambda: Factor("a", CATEGORICAL, levels=(F16,)),
        "levels must be two with different names",
    ),
    (
        lambda: Factor("a", CATEGORICAL, 1, levels=(F16, Q8)),
        "low, high, flag and key are numeric only",
    ),
    (
        lambda: Limit(" ", Comparator.LE, 1),
        "response must not be blank",
    ),
    (
        lambda: Objective(" ", Goal.MAXIMIZE),
        "response must not be blank",
    ),
    (
        lambda: Design(DesignType.FULL, center_points=-1),
        "center_points must be zero or more",
    ),
    (lambda: Measurement(" "), "case must not be blank"),
    (
        lambda: Measurement("a", max_tokens=0),
        "max_tokens must be at least 1",
    ),
    (
        lambda: Measurement("a", requests=0),
        "requests must be at least 1",
    ),
    (
        lambda: Measurement("a", warmup_requests=-1),
        "warmup_requests must be zero or more",
    ),
    (
        lambda: Measurement("a", abort_if_foreign_gpu_mb_over=-1),
        "abort_if_foreign_gpu_mb_over must be >= 0",
    ),
    (
        lambda: Measurement("a", block_minutes=0),
        "block_minutes must be at least 1",
    ),
    (
        lambda: Measurement("a", sample_every_s=0),
        "sample_every_s must be above 0",
    ),
    (
        lambda: Measurement("a", cooldown_gpu_temp_c=0),
        "cooldown_gpu_temp_c must be above 0",
    ),
    (
        lambda: Measurement("a", cooldown_timeout_s=-1),
        "cooldown_timeout_s must be zero or more",
    ),
    (lambda: Guard("ifeval", items=0), "items must be at least 1"),
    (
        lambda: RunSetting((" ",)),
        "flags must not hold a blank line",
    ),
    (
        lambda: RunSetting((), context_length=0),
        "context_length must be at least 1",
    ),
    (
        lambda: replace(RESPONSE, name="1x"),
        "name must be an identifier",
    ),
    (
        lambda: replace(RESPONSE, label=" "),
        "label must not be blank",
    ),
    (
        lambda: make_experiment(factors=()),
        "factors must not be empty",
    ),
    (
        lambda: make_experiment(factors=(BATCH, BATCH)),
        "factors must have different names",
    ),
    (
        lambda: make_experiment(responses=()),
        "responses must not be empty",
    ),
    (
        lambda: make_experiment(responses=("gen_tps", "gen_tps")),
        "responses must not repeat",
    ),
    (
        lambda: make_experiment(responses=("vram_used_mb",)),
        "objective response must be in responses",
    ),
    (
        lambda: make_experiment(responses=("gen_tps",)),
        "limit response must be in responses",
    ),
)

ACCEPTED_AT_THE_EDGE: tuple[Build, ...] = (
    lambda: Measurement("a", max_tokens=1),
    lambda: Measurement("a", requests=1),
    lambda: Measurement("a", abort_if_foreign_gpu_mb_over=0),
    lambda: Measurement("a", cooldown_gpu_temp_c=0.5),
    lambda: Guard("ifeval", items=1),
    lambda: RunSetting((), context_length=1),
    lambda: Factor("a", NUMERIC, 1, 2, flag="--a", scale=Scale.LOG),
)


def message_of(build: Build) -> str:
    """
    Build an object that must be refused and return the message.

    :param Build build: Builds the invalid object.
    :returns: The text of the ValueError.
    :rtype: str
    """
    with pytest.raises(ValueError, match=r".") as caught:
        build()
    return str(caught.value)


@pytest.mark.parametrize(("build", "message"), REJECTED)
def test_invalid_values_say_exactly_what_is_wrong(
    build: Build, message: str
) -> None:
    """
    Each invalid value is refused with its exact message.

    :param Build build: Builds the invalid object.
    :param str message: The message it must carry.
    :returns: None when the message is exactly the expected text.
    :rtype: None
    """
    assert message_of(build) == message


@pytest.mark.parametrize("build", ACCEPTED_AT_THE_EDGE)
def test_the_smallest_allowed_value_is_accepted(build: Build) -> None:
    """
    A value at the allowed edge is not refused.

    :param Build build: Builds an object at the edge.
    :returns: None when it builds without an error.
    :rtype: None
    """
    assert build() is not None
