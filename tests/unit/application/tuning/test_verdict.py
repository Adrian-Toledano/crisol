"""Tests for the confirmation verdict.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime

from crisol.application.tuning.verdict import confirm_verdict
from crisol.domain.tuning import Comparator, Goal, Limit, Objective, RunSetting
from crisol.domain.tuning_runs import (
    ConfirmVerdict,
    PlannedRun,
    Prediction,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

START = StartState(40.0, False, 0, False)
OBJECTIVE = Objective(
    "tps", Goal.MAXIMIZE, (Limit("vram", Comparator.LE, 6500),)
)
PREDICTIONS = (
    Prediction("tps", 20.0, 18.0, 22.0),
    Prediction("vram", 6000.0, 5800.0, 6200.0),
)


def run(
    kind: RunKind,
    tps: float,
    vram: float,
    status: RunStatus = RunStatus.OK,
) -> RunRecord:
    """
    Build a confirmation run record.

    :param RunKind kind: BEST or BASELINE.
    :param float tps: The speed.
    :param float vram: The memory.
    :param RunStatus status: How the run ended.
    :returns: The record.
    :rtype: RunRecord
    """
    planned = PlannedRun(1, 1, 0, kind, 1, (1.0,))
    error = "boom" if status is RunStatus.FAILED else ""
    return RunRecord(
        planned,
        status,
        RunSetting(()),
        (("tps", tps), ("vram", vram)),
        START,
        "b1",
        datetime(2026, 1, 1, tzinfo=UTC),
        1.0,
        error,
    )


def verdict(
    best: tuple[RunRecord, ...],
    base: tuple[RunRecord, ...] | None = None,
    bar: float | None = 0.4,
    guard_loss: bool | None = False,
    objective: Objective = OBJECTIVE,
) -> ConfirmVerdict:
    """
    Run the verdict with the shared predictions.

    :param tuple[RunRecord, ...] best: The best-point runs.
    :param tuple[RunRecord, ...] | None base: The baseline runs; a
        default of 16 tok/s when omitted.
    :param float | None bar: The noise bar.
    :param bool | None guard_loss: The guard result.
    :param Objective objective: The objective.
    :returns: The verdict.
    :rtype: ConfirmVerdict
    """
    baseline = base or (run(RunKind.BASELINE, 16.0, 5000),)
    return confirm_verdict(
        objective, PREDICTIONS, best, baseline, bar, guard_loss
    )


def good() -> tuple[RunRecord, ...]:
    """
    Build runs that match the predictions.

    :returns: Three runs of 20 tok/s at 6000 MiB.
    :rtype: tuple[RunRecord, ...]
    """
    return tuple(run(RunKind.BEST, 20.0, 6000) for _ in range(3))


def test_all_checks_pass() -> None:
    """
    Check the passing case.

    :returns: None; a pass means passed with no failure lines.
    :rtype: None
    """
    result = verdict(good())
    assert result.passed is True
    assert result.failures == ()


def test_measured_outside_the_interval_fails() -> None:
    """
    Check the interval rule.

    :returns: None; a pass means a failure line saying tps left the
        predicted range.
    :rtype: None
    """
    slow = tuple(run(RunKind.BEST, 15.0, 6000) for _ in range(3))
    result = verdict(slow)
    assert result.passed is False
    assert any("outside the predicted" in line for line in result.failures)


def test_measured_over_a_limit_fails() -> None:
    """
    Check the limit rule on the measured mean.

    :returns: None; a pass means a failure naming vram.
    :rtype: None
    """
    fat = tuple(run(RunKind.BEST, 20.0, 6600) for _ in range(3))
    result = verdict(fat)
    assert result.passed is False
    assert any("vram" in line and "limit" in line for line in result.failures)


def test_gain_not_above_the_noise_bar_fails() -> None:
    """
    Check the baseline comparison.

    :returns: None; a pass means a failure when the gain is 0.2 under a
        bar of 0.4.
    :rtype: None
    """
    base = (run(RunKind.BASELINE, 19.8, 5000),)
    result = verdict(good(), base)
    assert result.passed is False
    assert any("baseline" in line for line in result.failures)


def test_minimize_gain_is_a_drop() -> None:
    """
    Check the gain direction for a minimize goal.

    :returns: None; a pass means a lower value than the baseline is a
        gain.
    :rtype: None
    """
    goal = Objective("vram", Goal.MINIMIZE)
    base = (run(RunKind.BASELINE, 16.0, 7000),)
    assert verdict(good(), base, objective=goal).passed is True


def test_quality_loss_fails() -> None:
    """
    Check the guard veto.

    :returns: None; a pass means a failure naming quality.
    :rtype: None
    """
    result = verdict(good(), guard_loss=True)
    assert result.passed is False
    assert any("quality" in line for line in result.failures)


def test_guard_not_run_fails() -> None:
    """
    Check that a missing guard result does not pass.

    :returns: None; a pass means a failure naming the guard.
    :rtype: None
    """
    result = verdict(good(), guard_loss=None)
    assert result.passed is False
    assert any("guard" in line for line in result.failures)


def test_no_usable_runs_fails() -> None:
    """
    Check the case with no usable confirmation or baseline run.

    :returns: None; a pass means it fails without raising.
    :rtype: None
    """
    dead = (run(RunKind.BEST, 20.0, 6000, status=RunStatus.FAILED),)
    assert verdict(dead).passed is False
    dead_base = (run(RunKind.BASELINE, 16.0, 1, status=RunStatus.FAILED),)
    assert verdict(good(), dead_base).passed is False


def test_several_failures_are_all_listed() -> None:
    """
    Check that every failed check gets its own line.

    :returns: None; a pass means at least three lines.
    :rtype: None
    """
    bad = tuple(run(RunKind.BEST, 15.0, 6600) for _ in range(3))
    result = verdict(bad, guard_loss=True)
    assert len(result.failures) >= 3


def only_tps(runs: tuple[RunRecord, ...]) -> tuple[RunRecord, ...]:
    """
    Strip the memory response from runs.

    :param tuple[RunRecord, ...] runs: The runs.
    :returns: Copies that measured only the speed.
    :rtype: tuple[RunRecord, ...]
    """
    return tuple(
        replace(item, responses=(("tps", item.value("tps") or 0.0),))
        for item in runs
    )


def only_vram(runs: tuple[RunRecord, ...]) -> tuple[RunRecord, ...]:
    """
    Strip the speed response from runs.

    :param tuple[RunRecord, ...] runs: The runs.
    :returns: Copies that measured only the memory.
    :rtype: tuple[RunRecord, ...]
    """
    return tuple(
        replace(item, responses=(("vram", item.value("vram") or 0.0),))
        for item in runs
    )


def test_a_mean_exactly_on_the_interval_ends_passes() -> None:
    """
    The prediction interval includes both of its ends.

    :returns: None; a pass means 18 and 22 pass and 17.99 and 22.01 fail.
    :rtype: None
    """
    for tps in (18.0, 22.0):
        runs = tuple(run(RunKind.BEST, tps, 6000) for _ in range(2))
        assert verdict(runs).passed is True
    for tps in (17.99, 22.01):
        runs = tuple(run(RunKind.BEST, tps, 6000) for _ in range(2))
        assert verdict(runs).passed is False


def test_a_mean_exactly_on_the_limit_passes() -> None:
    """
    A measured mean equal to the limit bound is allowed.

    :returns: None; a pass means 6500 passes the limit check (the
        interval is widened to hold it).
    :rtype: None
    """
    wide = (
        Prediction("tps", 20.0, 18.0, 22.0),
        Prediction("vram", 6000.0, 5800.0, 7000.0),
    )
    on_bound = tuple(run(RunKind.BEST, 20.0, 6500) for _ in range(2))
    base = (run(RunKind.BASELINE, 16.0, 5000),)
    result = confirm_verdict(OBJECTIVE, wide, on_bound, base, 0.4, False)
    assert result.passed is True


def test_a_missing_limit_response_is_reported_once() -> None:
    """
    An unmeasured limit response fails the interval check only.

    :returns: None; a pass means one failure saying vram was not measured
        and none about the limit.
    :rtype: None
    """
    result = verdict(only_tps(good()))
    assert result.passed is False
    assert result.failures == ("vram was not measured",)


def test_a_baseline_without_the_objective_response_fails() -> None:
    """
    The gain cannot be judged without a baseline value.

    :returns: None; a pass means the gain failure names the baseline.
    :rtype: None
    """
    base = only_vram((run(RunKind.BASELINE, 16.0, 5000),))
    result = verdict(good(), base=base)
    assert result.passed is False
    assert len(result.failures) == 1
    assert "missing for the baseline" in result.failures[0]


def test_one_side_without_a_usable_run_fails() -> None:
    """
    Usable best runs need a usable baseline, and the other way round.

    :returns: None; a pass means the same single failure both ways.
    :rtype: None
    """
    broken = (run(RunKind.BASELINE, 16.0, 5000, RunStatus.FAILED),)
    broken_best = tuple(
        run(RunKind.BEST, 20.0, 6000, RunStatus.FAILED) for _ in range(2)
    )
    no_base = verdict(good(), base=broken)
    no_best = verdict(broken_best)
    assert no_base.passed is False
    assert no_best.passed is False
    assert no_base.failures == no_best.failures
    assert "no usable" in no_base.failures[0]


def test_a_gain_equal_to_the_bar_fails() -> None:
    """
    The gain must be above the bar, not equal to it.

    :returns: None; a pass means a gain of exactly 4 fails against a bar
        of 4, and fails at zero without a bar, and passes just above.
    :rtype: None
    """
    equal = verdict(good(), bar=4.0)
    assert equal.passed is False
    assert "gain" in equal.failures[0]
    base_equal = (run(RunKind.BASELINE, 20.0, 5000),)
    assert verdict(good(), base=base_equal, bar=None).passed is False
    above = (run(RunKind.BASELINE, 19.5, 5000),)
    assert verdict(good(), base=above, bar=None).passed is True


def test_failure_messages_read_in_full() -> None:
    """
    Each failure line is the sentence the report shows.

    :returns: None; a pass means the exact text of the no-run, guard and
        gain lines.
    :rtype: None
    """
    broken = (run(RunKind.BASELINE, 16.0, 5000, RunStatus.FAILED),)
    assert verdict(good(), base=broken).failures == (
        "no usable confirmation or baseline run",
    )
    assert verdict(good(), guard_loss=None).failures == (
        "the quality guard did not run",
    )
    assert verdict(good(), guard_loss=True).failures == (
        "the quality guard found a loss",
    )
    gain = verdict(good(), bar=4.0).failures
    assert gain == (
        "tps gain over the baseline is 4, not above the noise bar",
    )
