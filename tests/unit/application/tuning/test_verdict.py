"""Tests for the confirmation verdict.

The file is ordered constants, helpers, then tests.
"""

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
