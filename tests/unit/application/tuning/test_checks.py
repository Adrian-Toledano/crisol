"""Tests for the design checks (invalid pairs, run count, time).

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace

import pytest

from crisol.application.tuning.checks import (
    TimeModel,
    check_design,
    estimate_minutes,
    invalid_reasons,
)
from crisol.application.tuning.design import build_design
from crisol.domain.tuning import (
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
    Level,
    Measurement,
    RunSetting,
)
from tests.unit.application.tuning.test_design_helpers import (
    BATCH,
    CTX,
    make_experiment,
    numeric,
)

UBATCH = Factor(
    name="ubatch",
    kind=FactorKind.NUMERIC,
    flag="--ubatch-size",
    low=128,
    high=1024,
)
FLASH = Factor(
    name="flash",
    kind=FactorKind.CATEGORICAL,
    levels=(
        Level("on", ("--flash-attn on",)),
        Level("off", ("--flash-attn off",)),
    ),
)
V_CACHE = Factor(
    name="vcache",
    kind=FactorKind.CATEGORICAL,
    levels=(
        Level("f16", ("--cache-type-v f16",)),
        Level("q8", ("--cache-type-v q8_0",)),
    ),
)
SMALL = Design(DesignType.FULL, 0, 1)


def checks_of(experiment: Experiment) -> tuple[str, ...]:
    """
    Run the design checks and return the invalid corner lines.

    :param Experiment experiment: The experiment.
    :returns: The lines.
    :rtype: tuple[str, ...]
    """
    return check_design(experiment, build_design(experiment)).invalid_corners


def test_ubatch_above_batch_is_invalid() -> None:
    """
    A micro-batch larger than the batch cannot run.

    :returns: None; a pass means batch 256-2048 against ubatch 512-4096
        flags the 3 corners where ubatch is larger.
    :rtype: None
    """
    wide = replace(UBATCH, low=512, high=4096)
    lines = checks_of(make_experiment((BATCH, wide), SMALL))
    assert len(lines) == 3
    assert all("ubatch" in line and "above batch" in line for line in lines)


def test_ubatch_below_batch_is_valid() -> None:
    """
    Ranges that never cross raise no complaint.

    :returns: None; a pass means no invalid corner for ubatch 128-1024
        and batch 1024-2048.
    :rtype: None
    """
    batch = replace(BATCH, low=1024, high=2048)
    assert checks_of(make_experiment((batch, UBATCH), SMALL)) == ()


def test_quantized_v_cache_without_flash_attention_is_invalid() -> None:
    """
    A quantized V cache needs flash attention.

    :returns: None; a pass means the corner with q8 and flash off is
        flagged and names both, and the other three are not.
    :rtype: None
    """
    lines = checks_of(make_experiment((V_CACHE, FLASH), SMALL))
    assert len(lines) == 1
    assert "flash attention" in lines[0]
    assert "q8_0" in lines[0]


def test_a_line_names_the_corner_and_its_coded_values() -> None:
    """
    The line says which corner it is.

    :returns: None; a pass means it starts with "corner 4" and lists
        vcache=+1, flash=+1 for the q8 and flash off corner.
    :rtype: None
    """
    line = checks_of(make_experiment((V_CACHE, FLASH), SMALL))[0]
    assert line.startswith("corner 4 (vcache=+1, flash=+1)")


def test_replicates_do_not_repeat_a_line() -> None:
    """
    An invalid corner is reported once however often it is repeated.

    :returns: None; a pass means 3 replicates still give one line.
    :rtype: None
    """
    design = Design(DesignType.FULL, 0, 3)
    lines = checks_of(make_experiment((V_CACHE, FLASH), design))
    assert len(lines) == 1


def test_short_spellings_of_flags_are_understood() -> None:
    """
    `-ub`, `-b`, `-fa` and `-ctv` count as their long forms.

    :returns: None; a pass means each short pair is judged like its long
        pair.
    :rtype: None
    """
    assert invalid_reasons(RunSetting(("-b 256", "-ub 512")))
    assert invalid_reasons(RunSetting(("-fa off", "-ctv q4_0")))


def test_one_flag_alone_is_not_judged() -> None:
    """
    The checks use only what the setting says.

    :returns: None; a pass means a lone ubatch, a lone V cache and
        flash attention on raise nothing.
    :rtype: None
    """
    assert not invalid_reasons(RunSetting(("--ubatch-size 4096",)))
    assert not invalid_reasons(RunSetting(("--cache-type-v q8_0",)))
    flash_on = RunSetting(("--cache-type-v q8_0", "--flash-attn on"))
    assert not invalid_reasons(flash_on)


def test_run_count_is_the_plan_length() -> None:
    """
    The report says how many runs there are.

    :returns: None; a pass means 3 factors, 2 replicates, 2 centers give
        18 runs.
    :rtype: None
    """
    experiment = make_experiment()
    assert check_design(experiment, build_design(experiment)).runs == 18


def test_time_estimate_follows_the_timing_model() -> None:
    """
    Minutes are runs times seconds per run.

    :returns: None; a pass means 10 runs of 30 s overhead plus 4
        requests (1 warmup, 3 measured) of 512 tokens at 128 tok/s
        (46 s each) give 10 * 46 / 60 minutes.
    :rtype: None
    """
    experiment = make_experiment(
        measurement=Measurement(case="long", max_tokens=512, requests=3)
    )
    timing = TimeModel(overhead_s=30.0, tokens_per_s=128.0)
    assert estimate_minutes(experiment, 10, timing) == pytest.approx(
        10 * 46 / 60
    )


def test_minutes_are_split_by_block() -> None:
    """
    The checks give the minutes of each block and their sum.

    :returns: None; a pass means two blocks of 9 runs have equal minutes
        that add up to the total.
    :rtype: None
    """
    experiment = make_experiment()
    checks = check_design(experiment, build_design(experiment))
    assert len(checks.minutes_per_block) == 2
    assert checks.minutes_per_block[0] == checks.minutes_per_block[1]
    assert sum(checks.minutes_per_block) == pytest.approx(checks.minutes)


def test_a_block_longer_than_the_sitting_warns() -> None:
    """
    A block that does not fit in the sitting is reported.

    :returns: None; a pass means a 1-minute sitting warns about block 1
        and the default sitting does not.
    :rtype: None
    """
    experiment = make_experiment()
    long = replace(
        experiment,
        measurement=replace(experiment.measurement, block_minutes=1),
    )
    assert any(
        "block 1" in w for w in check_design(long, build_design(long)).warnings
    )
    assert not any(
        "block" in w
        for w in check_design(experiment, build_design(experiment)).warnings
    )


def test_no_center_points_warns_about_curvature() -> None:
    """
    Without centers the curvature cannot be tested.

    :returns: None; a pass means a warning when center_points is 0.
    :rtype: None
    """
    experiment = make_experiment((numeric("a"), CTX), SMALL)
    warnings = check_design(experiment, build_design(experiment)).warnings
    assert any("curvature" in w for w in warnings)
