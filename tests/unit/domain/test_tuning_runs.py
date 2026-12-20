"""Tests for the run records and the fitted-model records.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime

import pytest

from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    Coefficient,
    ConfirmVerdict,
    CurvatureTest,
    DesignPlan,
    FittedModel,
    GpuReading,
    MeasuredPoint,
    Phase,
    PlannedRun,
    Prediction,
    Repeatability,
    Residuals,
    RunKind,
    RunRecord,
    RunStatus,
    SensorSample,
    StartState,
)

READING = GpuReading(
    power_w=60.0,
    temp_c=55.0,
    sm_clock_mhz=2400,
    mem_clock_mhz=8500,
    util_gpu_pct=90,
    util_mem_pct=40,
    throttle_reasons=(),
    mem_used_mb=3000,
    mem_total_mb=8188,
)
PLANNED = PlannedRun(
    order=1,
    block=1,
    std_order=3,
    kind=RunKind.CORNER,
    replicate=1,
    coded=(-1.0, 1.0),
)
START = StartState(
    gpu_temp_c=40.0, throttled=False, foreign_gpu_mb=120, dirty=False
)


def make_record(**changes: object) -> RunRecord:
    """
    Build a valid run record, with some fields replaced.

    :param object changes: Fields to replace on the valid base.
    :returns: The record.
    :rtype: RunRecord
    """
    base = RunRecord(
        planned=PLANNED,
        status=RunStatus.OK,
        setting=RunSetting(("--batch-size 256",), 2048),
        responses=(("gen_tps", 110.5), ("vram_used_mb", 3900.0)),
        start=START,
        server_build="b13119",
        started_at=datetime(2026, 12, 19, tzinfo=UTC),
        duration_s=62.0,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_gpu_reading_keeps_its_fields_and_is_frozen() -> None:
    """
    A reading stores what the sensor returned and cannot be changed.

    :returns: None. A pass means the fields are kept and assignment
        raises.
    :rtype: None
    """
    assert (READING.power_w, READING.mem_total_mb) == (60.0, 8188)
    with pytest.raises(FrozenInstanceError):
        READING.power_w = 1.0  # type: ignore[misc]


def test_a_reading_may_have_no_power() -> None:
    """
    An unavailable power is None and the rest of the reading is valid.

    :returns: None. A pass means a reading built with power None keeps
        None.
    :rtype: None
    """
    assert replace(READING, power_w=None).power_w is None


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"power_w": -1.0}, "power_w"),
        ({"temp_c": -1.0}, "temp_c"),
        ({"sm_clock_mhz": -1}, "sm_clock_mhz"),
        ({"util_gpu_pct": -1}, "util_gpu_pct"),
        ({"mem_used_mb": 9000}, "mem_used_mb"),
        ({"mem_used_mb": -1}, "mem_used_mb"),
    ],
)
def test_gpu_reading_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A negative value, or memory used above the total, is refused.

    :param dict changes: Fields to replace on a valid reading.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(READING, **changes)  # type: ignore[arg-type]


def test_sensor_sample_keeps_phase_and_time() -> None:
    """
    A sample pairs a reading with its time and phase, and refuses a
    negative time.

    :returns: None. A pass means the fields are kept and a negative time
        raises.
    :rtype: None
    """
    sample = SensorSample(0.5, Phase.DECODE, READING)
    assert (sample.at_s, sample.phase, sample.reading) == (
        0.5,
        Phase.DECODE,
        READING,
    )
    with pytest.raises(ValueError, match="at_s"):
        SensorSample(-0.1, Phase.PREFILL, READING)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"order": 0}, "order"),
        ({"block": 0}, "block"),
        ({"std_order": -1}, "std_order"),
        ({"replicate": 0}, "replicate"),
        ({"coded": ()}, "coded"),
        ({"coded": (2.0, 0.0)}, "coded"),
    ],
)
def test_planned_run_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A planned run needs positive positions and coded values in [-1, 1].

    :param dict changes: Fields to replace on a valid run.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        replace(PLANNED, **changes)  # type: ignore[arg-type]


def test_design_plan_counts_blocks_and_requires_runs() -> None:
    """
    A plan keeps its runs and its aliases, and refuses an empty run list.

    :returns: None. A pass means the fields are kept and no runs raise.
    :rtype: None
    """
    plan = DesignPlan(
        factor_names=("a", "b"),
        runs=(PLANNED,),
        blocks=1,
        resolution=None,
        aliases=(),
    )
    assert plan.runs == (PLANNED,)
    with pytest.raises(ValueError, match="runs"):
        replace(plan, runs=())
    with pytest.raises(ValueError, match="blocks"):
        replace(plan, blocks=0)


def test_start_state_marks_a_dirty_start() -> None:
    """
    A start state keeps the temperature, throttle and foreign GPU use.

    :returns: None. A pass means the values are kept and a negative
        foreign use is refused.
    :rtype: None
    """
    assert (START.gpu_temp_c, START.foreign_gpu_mb) == (40.0, 120)
    with pytest.raises(ValueError, match="foreign_gpu_mb"):
        replace(START, foreign_gpu_mb=-1)


def test_run_record_looks_up_a_response_value() -> None:
    """
    `value` returns the stored number, or None when the run lacks it.

    :returns: None. A pass means a stored name gives its number and a
        missing one gives None.
    :rtype: None
    """
    record = make_record()
    assert record.value("gen_tps") == 110.5
    assert record.value("power_w") is None


def test_run_record_usable_only_when_ok() -> None:
    """
    Only an OK run is used by the fit; failed and dirty runs are kept but
    excluded.

    :returns: None. A pass means `usable` is True for OK only.
    :rtype: None
    """
    assert make_record().usable is True
    assert make_record(status=RunStatus.FAILED, error="x").usable is False
    assert make_record(status=RunStatus.DIRTY).usable is False


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"duration_s": -1.0}, "duration_s"),
        ({"server_build": " "}, "server_build"),
        ({"status": RunStatus.FAILED, "error": ""}, "error"),
        ({"responses": (("a", 1.0), ("a", 2.0))}, "responses"),
    ],
)
def test_run_record_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    A negative duration, a blank build, a failure without a reason and a
    repeated response are refused.

    :param dict changes: Fields to replace on a valid record.
    :param str field: The field the message must name.
    :returns: None. A pass means ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        make_record(**changes)


def test_prediction_interval_must_hold_the_value() -> None:
    """
    A prediction needs low at most value at most high.

    :returns: None. A pass means a valid one is kept and a bad one
        raises.
    :rtype: None
    """
    assert Prediction("gen_tps", 100.0, 95.0, 105.0).value == 100.0
    with pytest.raises(ValueError, match="low"):
        Prediction("gen_tps", 100.0, 101.0, 105.0)


def test_fitted_records_keep_their_fields() -> None:
    """
    The analysis records store what the analysis pieces put in them.

    :returns: None. A pass means a model, curvature test, residuals and
        repeatability record keep their fields.
    :rtype: None
    """
    coefficient = Coefficient("A", 4.0, 0.5, 8.0, True)
    model = FittedModel("gen_tps", (coefficient,), 0.7, 8, 9, 18, 1.4)
    curvature = CurvatureTest("gen_tps", 100.0, 98.0, 2.0, 3.1, True, False)
    residuals = Residuals("gen_tps", ((1, 0.1), (2, -0.1)), 0.0, False)
    noise = Repeatability("gen_tps", 5, 110.0, 1.0, 0.9, 2.0)
    assert model.coefficients == (coefficient,)
    assert (curvature.significant, residuals.drift) == (True, False)
    assert noise.smallest_visible_effect == 2.0


def test_choice_and_verdict_keep_their_fields() -> None:
    """
    A choice holds the candidate and its warnings; a verdict holds why it
    failed.

    :returns: None. A pass means the fields are kept.
    :rtype: None
    """
    candidate = Candidate(
        coded=(1.0, -1.0),
        predictions=(Prediction("gen_tps", 120.0, 115.0, 125.0),),
        tight=False,
        changes=1,
    )
    choice = Choice(
        outcome=ChoiceOutcome.BEST,
        candidate=candidate,
        gain=10.0,
        noise_bar=2.0,
        warnings=("edge of range",),
    )
    verdict = ConfirmVerdict(False, ("vram over limit",))
    point = MeasuredPoint((1.0, -1.0), (("gen_tps", 119.0),), 3, True)
    assert choice.candidate == candidate
    assert (verdict.passed, point.runs) == (False, 3)


def test_choice_needs_a_candidate_unless_nothing_is_chosen() -> None:
    """
    A BEST choice without a candidate is refused; NO_GAIN may have none.

    :returns: None. A pass means BEST with no candidate raises and
        NO_GAIN with none is kept.
    :rtype: None
    """
    with pytest.raises(ValueError, match="candidate"):
        Choice(ChoiceOutcome.BEST, None, None, None, ())
    assert Choice(ChoiceOutcome.NO_GAIN, None, 0.0, 2.0, ()).gain == 0.0
