"""Tests that pin the exact messages and edges of the run records.

The file is ordered constants, helpers, then tests.
"""

from collections.abc import Callable
from dataclasses import replace

import pytest

from crisol.domain.tuning_runs import (
    Choice,
    ChoiceOutcome,
    DesignPlan,
    GpuReading,
    Phase,
    Prediction,
    RunStatus,
    SensorSample,
)
from tests.unit.domain.test_tuning_runs import (
    PLANNED,
    READING,
    START,
    make_record,
)

type Build = Callable[[], object]

NON_NEGATIVE_READING_FIELDS = (
    "temp_c",
    "sm_clock_mhz",
    "mem_clock_mhz",
    "util_gpu_pct",
    "util_mem_pct",
    "mem_used_mb",
    "mem_total_mb",
)

REJECTED: tuple[tuple[Build, str], ...] = (
    (
        lambda: replace(READING, power_w=-1.0),
        "power_w must be zero or more",
    ),
    (
        lambda: replace(READING, mem_used_mb=8189),
        "mem_used_mb must not exceed mem_total_mb",
    ),
    (
        lambda: SensorSample(-1.0, Phase.DECODE, READING),
        "at_s must be zero or more",
    ),
    (
        lambda: replace(PLANNED, order=0),
        "order must be at least 1",
    ),
    (
        lambda: replace(PLANNED, block=0),
        "block must be at least 1",
    ),
    (
        lambda: replace(PLANNED, std_order=-1),
        "std_order must be zero or more",
    ),
    (
        lambda: replace(PLANNED, replicate=0),
        "replicate must be at least 1",
    ),
    (
        lambda: replace(PLANNED, coded=(2.0,)),
        "coded must be non-empty, values in [-1, 1]",
    ),
    (
        lambda: DesignPlan(("a",), (), 1, None, ()),
        "runs must not be empty",
    ),
    (
        lambda: DesignPlan(("a",), (PLANNED,), 0, None, ()),
        "blocks must be at least 1",
    ),
    (
        lambda: replace(START, foreign_gpu_mb=-1),
        "foreign_gpu_mb must be zero or more",
    ),
    (
        lambda: make_record(server_build=" "),
        "server_build must not be blank",
    ),
    (
        lambda: make_record(duration_s=-1.0),
        "duration_s must be zero or more",
    ),
    (
        lambda: make_record(responses=(("a", 1.0), ("a", 2.0))),
        "responses must not repeat a name",
    ),
    (
        lambda: make_record(status=RunStatus.FAILED, error=" "),
        "error must say why a failed run failed",
    ),
    (
        lambda: Prediction("gen_tps", 5.0, 1.0, 2.0),
        "low <= value <= high must hold",
    ),
    (
        lambda: Choice(ChoiceOutcome.BEST, None, None, None, ()),
        "a BEST choice needs a candidate",
    ),
)

ACCEPTED_AT_THE_EDGE: tuple[Build, ...] = (
    lambda: replace(READING, power_w=0.0),
    lambda: GpuReading(0.0, 0, 0, 0, 0, 0, (), 0, 0),
    lambda: replace(READING, mem_used_mb=READING.mem_total_mb),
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


@pytest.mark.parametrize("field", NON_NEGATIVE_READING_FIELDS)
def test_a_negative_reading_names_its_field(field: str) -> None:
    """
    Each numeric field of a reading is refused below zero, by name.

    :param str field: The field set to -1.
    :returns: None when the message names the field exactly.
    :rtype: None
    """
    changes: dict[str, object] = {field: -1}
    message = message_of(lambda: replace(READING, **changes))  # type: ignore[arg-type]
    assert message == f"{field} must be zero or more"


@pytest.mark.parametrize(("build", "message"), REJECTED)
def test_invalid_records_say_exactly_what_is_wrong(
    build: Build, message: str
) -> None:
    """
    Each invalid record is refused with its exact message.

    :param Build build: Builds the invalid object.
    :param str message: The message it must carry.
    :returns: None when the message is exactly the expected text.
    :rtype: None
    """
    assert message_of(build) == message


@pytest.mark.parametrize("build", ACCEPTED_AT_THE_EDGE)
def test_the_smallest_allowed_reading_is_accepted(build: Build) -> None:
    """
    A value at the allowed edge is not refused.

    :param Build build: Builds an object at the edge.
    :returns: None when it builds without an error.
    :rtype: None
    """
    assert build() is not None
