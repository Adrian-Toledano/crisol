"""Tests for the design checks (invalid pairs, run count, time).

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace

import pytest

from crisol.application.tuning.checks import (
    TimeModel,
    check_design,
    design_warnings,
    estimate_minutes,
    flag_values,
    invalid_reasons,
    point_line,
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
    Scale,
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


def test_ubatch_equal_to_batch_is_valid_and_above_it_is_not() -> None:
    """
    The micro-batch may equal the batch; one more is refused.

    :returns: None; a pass means 256 with 256 is fine, 257 names both.
    :rtype: None
    """
    assert not invalid_reasons(RunSetting(("-b 256", "-ub 256")))
    reasons = invalid_reasons(RunSetting(("-b 256", "-ub 257")))
    assert reasons == ["ubatch 257 is above batch 256"]


@pytest.mark.parametrize("value", ["auto", "256.5", "-5", ""])
def test_a_batch_that_is_not_a_whole_number_is_not_judged(value: str) -> None:
    """
    Only digits count as a batch size.

    :param str value: The batch value.
    :returns: None; a pass means no reason with a small ubatch.
    :rtype: None
    """
    assert not invalid_reasons(RunSetting((f"--batch-size {value}",)))
    assert not invalid_reasons(
        RunSetting((f"--batch-size {value}", "--ubatch-size 4096"))
    )
    assert not invalid_reasons(
        RunSetting(("--batch-size 8", f"--ubatch-size {value}"))
    )


@pytest.mark.parametrize("flash", ["-fa", "--flash-attn"])
@pytest.mark.parametrize("off", ["off", "0", "false"])
@pytest.mark.parametrize("cache", ["-ctv", "--cache-type-v"])
def test_every_spelling_of_flash_off_and_cache_is_understood(
    flash: str, off: str, cache: str
) -> None:
    """
    Each flash spelling and off value judges a quantized V cache.

    :param str flash: The flash-attention flag.
    :param str off: A value that means off.
    :param str cache: The V cache flag.
    :returns: None; a pass means one reason naming the cache type.
    :rtype: None
    """
    reasons = invalid_reasons(RunSetting((f"{flash} {off}", f"{cache} q4_0")))
    assert len(reasons) == 1
    assert "q4_0" in reasons[0]


@pytest.mark.parametrize("ubatch", ["-ub", "--ubatch-size"])
@pytest.mark.parametrize("batch", ["-b", "--batch-size"])
def test_every_spelling_of_batch_flags_is_understood(
    ubatch: str, batch: str
) -> None:
    """
    Each batch and ubatch spelling is judged.

    :param str ubatch: The ubatch flag.
    :param str batch: The batch flag.
    :returns: None; a pass means one reason.
    :rtype: None
    """
    assert len(invalid_reasons(RunSetting((f"{batch} 8", f"{ubatch} 9")))) == 1


@pytest.mark.parametrize("cache", ["f16", "bf16", "f32"])
def test_an_unquantized_cache_without_flash_is_valid(cache: str) -> None:
    """
    Only quantized V caches need flash attention.

    :param str cache: The unquantized type.
    :returns: None; a pass means no reason with flash off.
    :rtype: None
    """
    setting = RunSetting(("--flash-attn off", f"--cache-type-v {cache}"))
    assert not invalid_reasons(setting)


def test_flash_off_without_a_cache_flag_is_not_judged() -> None:
    """
    No V cache flag means nothing quantized is asked for.

    :returns: None; a pass means no reason, and none for a bare flag with
        no value either.
    :rtype: None
    """
    assert not invalid_reasons(RunSetting(("--flash-attn off",)))
    assert not invalid_reasons(
        RunSetting(("--flash-attn", "--cache-type-v q8_0"))
    )


def test_the_last_line_of_a_repeated_flag_wins() -> None:
    """
    A flag given twice takes its later value.

    :returns: None; a pass means the order of the two lines decides.
    :rtype: None
    """
    fine = RunSetting(("-ub 4096", "-ub 64", "-b 256"))
    bad = RunSetting(("-ub 64", "-ub 4096", "-b 256"))
    assert not invalid_reasons(fine)
    assert invalid_reasons(bad)


def test_a_center_point_line_comes_after_its_corners() -> None:
    """
    The center point is named as such, and lines follow the run order.

    :returns: None; a pass means corner 1, corner 3 and then the center
        point, even when the plan lists the runs reversed.
    :rtype: None
    """
    batch = Factor(
        name="batch",
        kind=FactorKind.NUMERIC,
        flag="--batch-size",
        low=8,
        high=64,
        scale=Scale.LOG,
    )
    ubatch = Factor(
        name="ubatch",
        kind=FactorKind.NUMERIC,
        flag="--ubatch-size",
        low=16,
        high=64,
    )
    design = Design(DesignType.FULL, 1, 1)
    experiment = make_experiment((batch, ubatch), design)
    plan = build_design(experiment)
    backwards = replace(plan, runs=tuple(reversed(plan.runs)))
    lines = check_design(experiment, backwards).invalid_corners
    assert lines == check_design(experiment, plan).invalid_corners
    assert len(lines) == 3
    by_order = {
        run.order: run.std_order
        for run in plan.runs
        if run.std_order in (1, 3)
    }
    centre = next(r.order for r in plan.runs if r.std_order == 0)
    expected = [f"corner {by_order[o]} (" for o in sorted(by_order)]
    expected.insert(sum(o < centre for o in by_order), "center point (")
    for line, start in zip(lines, expected, strict=True):
        assert line.startswith(start)
    assert any("center point (batch=0, ubatch=0)" in line for line in lines)
    assert any("corner 1 (batch=-1, ubatch=-1)" in line for line in lines)
    assert any("corner 3 (batch=-1, ubatch=+1)" in line for line in lines)


def test_a_block_exactly_at_the_sitting_does_not_warn() -> None:
    """
    Only a block over the sitting is reported.

    :returns: None; a pass means no warning at 30 of 30 minutes, one at
        just over, and the block number is counted from 1.
    :rtype: None
    """
    experiment = make_experiment()
    sitting = experiment.measurement.block_minutes
    at_limit = design_warnings(experiment, (float(sitting), 1.0), TimeModel())
    over = design_warnings(experiment, (1.0, sitting + 0.5), TimeModel())
    assert not any("block" in line for line in at_limit)
    assert any(line.startswith("block 2 takes about") for line in over)
    assert any(f"over the {sitting} min sitting" in line for line in over)


def test_replicates_do_not_hide_the_later_invalid_corners() -> None:
    """
    A repeated corner is skipped, and the lines after it still come.

    :returns: None; a pass means two replicates give the same three lines
        as one.
    :rtype: None
    """
    batch = Factor(
        name="batch",
        kind=FactorKind.NUMERIC,
        flag="--batch-size",
        low=8,
        high=64,
        scale=Scale.LOG,
    )
    ubatch = Factor(
        name="ubatch",
        kind=FactorKind.NUMERIC,
        flag="--ubatch-size",
        low=16,
        high=64,
    )
    experiment = make_experiment(
        (batch, ubatch), Design(DesignType.FULL, 1, 2)
    )
    plan = build_design(experiment)
    ranked = sorted(plan.runs, key=lambda r: (r.std_order, r.replicate))
    runs = tuple(replace(run, order=i + 1) for i, run in enumerate(ranked))
    lines = check_design(experiment, replace(plan, runs=runs)).invalid_corners
    assert len(lines) == 3


def test_a_flag_value_may_hold_spaces() -> None:
    """
    The value is everything after the first space.

    :returns: None; a pass means "--a b c" gives the name and "b c".
    :rtype: None
    """
    setting = RunSetting(("--a b c", "  --d  e ", "--bare"))
    assert flag_values(setting) == {"--a": "b c", "--d": "e", "--bare": ""}


def test_a_tab_separates_a_flag_from_its_value() -> None:
    """
    Any whitespace ends the flag name, not only a space.

    :returns: None; a pass means a tab gives the name and the value.
    :rtype: None
    """
    setting = RunSetting(("-ub\t64",))
    assert flag_values(setting) == {"-ub": "64"}


def test_an_attached_value_keeps_its_tail() -> None:
    """
    `-ub=64 extra` reads as the name and the value "64 extra".

    :returns: None; a pass means the tail after the space is kept.
    :rtype: None
    """
    setting = RunSetting(("-ub=64 extra",))
    assert flag_values(setting) == {"-ub": "64 extra"}


def test_the_equals_spelling_is_read_as_name_and_value() -> None:
    """
    `--flag=value` gives the same name and value as `--flag value`.

    :returns: None; a pass means both spellings read the same.
    :rtype: None
    """
    spaced = RunSetting(("--cache-type-k q8_0", "-ub 64"))
    equals = RunSetting(("--cache-type-k=q8_0", "-ub=64"))
    assert flag_values(equals) == flag_values(spaced)
    assert flag_values(equals) == {"--cache-type-k": "q8_0", "-ub": "64"}


@pytest.mark.parametrize(
    "flags",
    [
        ("--cache-type-v=q8_0", "--flash-attn=off"),
        ("-ctv=q8_0", "-fa=off"),
    ],
)
def test_the_equals_spelling_trips_the_quantized_cache_check(
    flags: tuple[str, ...],
) -> None:
    """
    A quantized V cache with flash off is found in the `=` spelling.

    :param tuple[str, ...] flags: The flag lines.
    :returns: None; a pass means one reason is given.
    :rtype: None
    """
    assert len(invalid_reasons(RunSetting(flags))) == 1


def test_the_equals_spelling_trips_the_ubatch_check() -> None:
    """
    A ubatch above the batch is found in the `=` spelling.

    :returns: None; a pass means one reason is given.
    :rtype: None
    """
    setting = RunSetting(("--batch-size=64", "--ubatch-size=128"))
    assert len(invalid_reasons(setting)) == 1


def test_the_quantized_cache_reason_reads_in_full() -> None:
    """
    The sentence names the cache type and says flash attention is off.

    :returns: None; a pass means the whole sentence matches.
    :rtype: None
    """
    setting = RunSetting(("--flash-attn off", "--cache-type-v q8_0"))
    assert invalid_reasons(setting) == [
        "a quantized V cache (q8_0) needs flash attention, which is off"
    ]


def test_the_no_center_warning_reads_in_full() -> None:
    """
    The warning says why centers matter.

    :returns: None; a pass means the whole sentence matches.
    :rtype: None
    """
    experiment = make_experiment((numeric("a"), CTX), SMALL)
    warnings = check_design(experiment, build_design(experiment)).warnings
    assert "no center points: curvature cannot be tested" in warnings


def energy_experiment(max_tokens: int) -> Experiment:
    """
    Build an experiment that reports energy with a given reply length.

    :param int max_tokens: The `max_tokens` of every request.
    :returns: The experiment.
    :rtype: Experiment
    """
    base = make_experiment(
        responses=("gen_tps", "energy_j_per_token"),
    )
    return replace(
        base, measurement=replace(base.measurement, max_tokens=max_tokens)
    )


def test_short_requests_warn_that_energy_reads_low() -> None:
    """
    Specify the short-request energy warning.

    :returns: None; a pass means 999 tokens at 100 tokens/s (9.99 s) warns,
        1000 tokens (10 s) does not, and the warning names the energy.
    :rtype: None
    """
    short = energy_experiment(999)
    enough = energy_experiment(1000)
    short_lines = check_design(short, build_design(short)).warnings
    enough_lines = check_design(enough, build_design(enough)).warnings
    assert any("energy" in line for line in short_lines)
    assert not any("energy" in line for line in enough_lines)


def test_the_short_request_warning_follows_the_assumed_speed() -> None:
    """
    Specify that the warning uses the time model's speed.

    :returns: None; a pass means 512 tokens warns at 100 tokens/s and
        does not at 40 tokens/s (12.8 s).
    :rtype: None
    """
    experiment = energy_experiment(512)
    plan = build_design(experiment)
    fast = check_design(experiment, plan, TimeModel(30.0, 100.0)).warnings
    slow = check_design(experiment, plan, TimeModel(30.0, 40.0)).warnings
    assert any("energy" in line for line in fast)
    assert not any("energy" in line for line in slow)


def test_no_energy_response_means_no_short_request_warning() -> None:
    """
    Specify that the warning is only for runs that report energy.

    :returns: None; a pass means 16 tokens with only `gen_tps` gives no
        energy warning.
    :rtype: None
    """
    base = make_experiment()
    experiment = replace(
        base, measurement=replace(base.measurement, max_tokens=16)
    )
    lines = check_design(experiment, build_design(experiment)).warnings
    assert not any("energy" in line for line in lines)


def test_the_short_request_warning_reads_in_full() -> None:
    """
    Specify the whole sentence of the short-request energy warning.

    :returns: None; a pass means 512 tokens at 100 tokens/s gives the
        exact line.
    :rtype: None
    """
    experiment = energy_experiment(512)
    lines = check_design(experiment, build_design(experiment)).warnings
    assert lines[-1] == (
        "max_tokens 512 lasts about 5.1 s at 100 tokens/s, under 10 s: "
        "energy per token reads low for short requests"
    )


def test_the_minutes_use_the_given_time_model() -> None:
    """
    Specify that check_design prices every block with its time model.

    :returns: None; a pass means a slower overhead gives more minutes in
        the total and in every block.
    :rtype: None
    """
    experiment = make_experiment()
    plan = build_design(experiment)
    base = check_design(experiment, plan, TimeModel(30.0, 100.0))
    slow = check_design(experiment, plan, TimeModel(300.0, 100.0))
    assert slow.minutes > base.minutes
    assert all(
        later > earlier
        for later, earlier in zip(
            slow.minutes_per_block, base.minutes_per_block, strict=True
        )
    )


def test_a_point_with_the_wrong_number_of_values_is_refused() -> None:
    """
    Specify that the factor names and the coded values must match.

    :returns: None; a pass means a run with one value for two factors
        raises ValueError.
    :rtype: None
    """
    experiment = make_experiment((numeric("a"), CTX), SMALL)
    plan = build_design(experiment)
    short = replace(plan.runs[0], coded=(1.0,))
    with pytest.raises(ValueError, match="shorter"):
        point_line(plan, short, "why")
