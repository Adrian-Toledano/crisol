"""Tests for the confirm service: the block, the guard and the verdict.

`tune choose` is replaced by a fixed choice, so the tests state which
point is confirmed; the runs and the guard go through the real code over
the rig of the runner tests. The provider answers by the preset it is
asked at, never by what a model would say.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning import confirm_service
from crisol.application.tuning.checks import estimate_minutes
from crisol.application.tuning.confirm_service import (
    confirm_experiment,
    estimate_confirmation,
    plan_confirmation,
    run_guard,
)
from crisol.application.tuning.confirm_store import load_confirmation
from crisol.application.tuning.design import build_design
from crisol.application.tuning.plan_service import RUNS_NAME, results_dir
from crisol.application.tuning.scratch_preset import find_leftovers
from crisol.application.tuning.store import RunStoreError, append_run
from crisol.application.tuning.tools import (
    BlockResult,
    StopReason,
    TuneError,
)
from crisol.application.tuning.tune_parts import deps_for
from crisol.domain.errors import ProviderError
from crisol.domain.tuning import Guard, RunSetting
from crisol.domain.tuning_runs import (
    Choice,
    ChoiceOutcome,
    PlannedRun,
    RunKind,
)
from tests.unit.application.tuning.confirm_support import (
    GUARD_COUNT,
    Harness,
    best_choice,
    make_harness,
)
from tests.unit.application.tuning.preset_fakes import BASE_CONTEXT, BASE_ID
from tests.unit.application.tuning.store_support import make_record

SCRATCH_ID = f"{BASE_ID}:tune"
BASELINE = RunSetting(())
BASELINE_ON_DISK = RunSetting((), BASE_CONTEXT)
BEST = RunSetting(
    ("--cache-type-k q8_0", "--cache-type-v q8_0"), context_length=8192
)
GUARD_PROBES = 2
GUARD_MINUTES = 2 * GUARD_COUNT * 20 / 60
NOTHING = {
    ChoiceOutcome.NO_GAIN: (
        "nothing to confirm: no distinguishable gain over the baseline"
    ),
    ChoiceOutcome.NONE_FEASIBLE: (
        "nothing to confirm: no candidate meets every limit"
    ),
}


def sink(record: object) -> None:
    """
    Ignore a progress record.

    :param object record: The record.
    :returns: Nothing.
    :rtype: None
    """
    del record


def run_the_guard(harness: Harness) -> None:
    """
    Call `run_guard` on the confirmation plan of the best point.

    :param Harness harness: The harness.
    :returns: Nothing.
    :rtype: None
    """
    experiment = harness.rig.deps.experiment
    candidate = best_choice().candidate
    assert candidate is not None
    plan = plan_confirmation(harness.parts, experiment, candidate)
    deps = deps_for(harness.parts, experiment)
    run_guard(harness.parts, deps, plan)


def record_before(harness: Harness, order: int, block: int) -> None:
    """
    Put a baseline run in `runs.csv`, as a noise run would be.

    :param Harness harness: The harness.
    :param int order: Its run order.
    :param int block: Its block.
    :returns: Nothing.
    :rtype: None
    """
    experiment = harness.rig.deps.experiment
    planned = PlannedRun(order, block, 0, RunKind.BASELINE, 1, (0.0, 0.0))
    record = replace(make_record(order, block=block), planned=planned)
    folder = results_dir(harness.parts.source, experiment)
    folder.mkdir(parents=True, exist_ok=True)
    append_run(folder / RUNS_NAME, experiment, record)


def test_the_guard_scores_the_baseline_first_then_the_best_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Score each setting on the same items, the baseline before the best.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the first eight answers came at the
        baseline setting, the next eight at the best one, and the items
        were asked once for the experiment's suite and count.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    run_the_guard(harness)
    trace = harness.trace
    chats = [detail for kind, detail in trace.events if kind == "chat"]
    assert chats == [BASELINE_ON_DISK] * GUARD_COUNT + [BEST] * GUARD_COUNT
    assert trace.item_calls == [("gsm8k", GUARD_COUNT)]


def test_the_guard_unloads_applies_then_waits_for_each_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Unload everything, write the preset, then wait for the reload.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means each wait comes after an unload and sees
        the setting already on disk, and the waits are for the baseline
        and then the best setting.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    run_the_guard(harness)
    steps = [
        event
        for event in harness.trace.events
        if event[0] in {"unload", "reload"}
    ]
    kinds = [kind for kind, _ in steps]
    assert kinds == [
        "unload",
        "reload",
        "unload",
        "unload",
        "reload",
        "unload",
    ]
    waited = [detail for kind, detail in steps if kind == "reload"]
    assert waited == [
        (BASELINE, BASELINE_ON_DISK, SCRATCH_ID),
        (BEST, BEST, SCRATCH_ID),
    ]


def test_the_guard_passes_the_think_switch_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Ask the guard items with thinking off, or leave the default.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `think: false` sends False and
        `think: true` sends None (the server default).
    :rtype: None
    """
    fast = make_harness(tmp_path / "fast", monkeypatch)
    run_the_guard(fast)
    assert fast.trace.thinks == [False] * (2 * GUARD_COUNT)
    thinking = Guard("gsm8k", items=GUARD_COUNT, think=True)
    slow = make_harness(tmp_path / "slow", monkeypatch, guard=thinking)
    run_the_guard(slow)
    assert slow.trace.thinks == [None] * (2 * GUARD_COUNT)


def test_a_confirmation_runs_the_block_and_saves_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Run three best runs and one baseline, judge them and save the result.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the report holds the four runs of the
        confirmation block, the verdict passed, the saved file agrees
        and no scratch preset is left.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    seen: list[object] = []
    report = confirm_experiment(harness.parts, harness.path, seen.append)
    kinds = sorted(record.planned.kind for record in report.records)
    assert kinds == [RunKind.BASELINE] + [RunKind.BEST] * 3
    assert len(seen) == 4
    assert report.verdict.passed is True
    folder = results_dir(harness.parts.source, harness.rig.deps.experiment)
    stored = load_confirmation(folder)
    assert stored.block == report.records[0].planned.block
    assert stored.verdict == report.verdict
    assert stored.guard == report.guard
    assert find_leftovers(harness.rig.deps.edit.edit) == ()


def test_a_guard_loss_fails_the_saved_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Fail the confirmation when the best point loses on the eval items.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the guard reports a loss, the verdict did
        not pass and says so, and the saved file says the same.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    harness.trace.wrong_on_best = True
    report = confirm_experiment(harness.parts, harness.path, sink)
    assert report.guard is not None
    assert report.guard.loss is True
    assert report.verdict.passed is False
    assert "the quality guard found a loss" in report.verdict.failures
    folder = results_dir(harness.parts.source, harness.rig.deps.experiment)
    stored = load_confirmation(folder)
    assert stored.verdict.passed is False
    assert stored.guard is not None
    assert stored.guard.loss is True


@pytest.mark.parametrize(
    ("noise_bar", "blocks"), [(1000.0, True), (5.0, False)]
)
def test_the_noise_bar_of_the_choice_reaches_the_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    noise_bar: float,
    blocks: bool,
) -> None:
    """
    Judge the gain against the noise bar of `tune choose`.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param float noise_bar: The bar of the choice.
    :param bool blocks: Whether the bar is above the measured gain.
    :returns: None. A pass means the gain failure appears only when the
        bar is above the gain.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch, best_choice(noise_bar))
    report = confirm_experiment(harness.parts, harness.path, sink)
    failures = " ".join(report.verdict.failures)
    assert ("not above the noise bar" in failures) is blocks
    assert report.verdict.passed is not blocks


def test_an_interrupted_block_says_how_to_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Stop with a message when the block did not finish.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means a TuneError names the runs left and
        `crisol tune confirm`, and no guard ran.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    stopped = BlockResult(3, (), 2, StopReason.INTERRUPTED)
    monkeypatch.setattr(confirm_service, "run_block", lambda *_a: stopped)
    with pytest.raises(TuneError) as caught:
        confirm_experiment(harness.parts, harness.path, sink)
    assert str(caught.value) == (
        "the confirmation stopped with 2 runs left; "
        "run `crisol tune confirm` again to resume"
    )
    assert harness.trace.item_calls == []


@pytest.mark.parametrize(
    "outcome", [ChoiceOutcome.NO_GAIN, ChoiceOutcome.NONE_FEASIBLE]
)
def test_nothing_to_confirm_without_a_best_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: ChoiceOutcome
) -> None:
    """
    Refuse to confirm when `tune choose` found no best point.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param ChoiceOutcome outcome: What the choice concluded.
    :returns: None. A pass means confirm and its estimate raise the
        reason, and nothing ran.
    :rtype: None
    """
    choice = Choice(outcome, None, None, None, ())
    harness = make_harness(tmp_path, monkeypatch, choice)
    with pytest.raises(TuneError) as caught:
        confirm_experiment(harness.parts, harness.path, sink)
    assert str(caught.value) == NOTHING[outcome]
    with pytest.raises(TuneError) as caught:
        estimate_confirmation(harness.parts, harness.path)
    assert str(caught.value) == NOTHING[outcome]
    assert harness.rig.provider.requests == []


def test_a_choice_with_a_candidate_but_no_gain_is_not_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Go by the outcome of the choice, not only by its candidate.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means a no-gain choice that still carries a
        candidate raises "nothing to confirm".
    :rtype: None
    """
    candidate = best_choice().candidate
    choice = Choice(ChoiceOutcome.NO_GAIN, candidate, 0.0, 1.0, ())
    harness = make_harness(tmp_path, monkeypatch, choice)
    with pytest.raises(TuneError, match="nothing to confirm"):
        confirm_experiment(harness.parts, harness.path, sink)
    assert harness.rig.provider.requests == []


@pytest.mark.parametrize("error", [OSError("disk"), RunStoreError("other")])
def test_a_failing_block_becomes_a_tune_error_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Map a file error of the confirmation block to a message.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the block raises.
    :returns: None. A pass means a TuneError with the error text and the
        scratch preset removed.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)

    def fail(*_arguments: object) -> object:
        raise error

    cleaned: list[object] = []
    monkeypatch.setattr(confirm_service, "run_block", fail)
    monkeypatch.setattr(confirm_service, "remove_scratch", cleaned.append)
    with pytest.raises(TuneError) as caught:
        confirm_experiment(harness.parts, harness.path, sink)
    assert str(caught.value) == str(error)
    assert len(cleaned) == 1


def test_a_provider_error_in_the_guard_becomes_a_tune_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Turn a server failure of the guard into a message and clean up.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means a TuneError with the error text, no
        saved confirmation and no scratch preset left.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    harness.trace.chat_error = ProviderError("server fell over")
    with pytest.raises(TuneError) as caught:
        confirm_experiment(harness.parts, harness.path, sink)
    assert str(caught.value) == "server fell over"
    assert find_leftovers(harness.rig.deps.edit.edit) == ()
    folder = results_dir(harness.parts.source, harness.rig.deps.experiment)
    assert not (folder / "confirm.json").exists()


def test_a_confirmation_that_cannot_be_saved_is_a_tune_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Say so when `confirm.json` cannot be written.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the message is "cannot save the
        confirmation" with the cause.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)

    def refuse(*_arguments: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(confirm_service, "save_confirmation", refuse)
    with pytest.raises(TuneError) as caught:
        confirm_experiment(harness.parts, harness.path, sink)
    assert str(caught.value) == "cannot save the confirmation: disk full"


def test_the_confirmation_is_numbered_after_the_design_and_the_noise_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Number the confirmation runs after every run on record.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the orders follow the design when the
        file is empty, and follow a noise run at order 100 when there is
        one; the noise run is not part of the report.
    :rtype: None
    """
    plain = make_harness(tmp_path / "plain", monkeypatch)
    design = build_design(plain.rig.deps.experiment)
    last = max(run.order for run in design.runs)
    report = confirm_experiment(plain.parts, plain.path, sink)
    orders = sorted(record.planned.order for record in report.records)
    assert orders == [last + n for n in range(1, 5)]
    noisy = make_harness(tmp_path / "noisy", monkeypatch)
    record_before(noisy, 100, 1)
    report = confirm_experiment(noisy.parts, noisy.path, sink)
    orders = sorted(record.planned.order for record in report.records)
    assert orders == [101, 102, 103, 104]


def test_only_the_confirmation_block_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Leave the runs of other blocks out of the report.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means every reported run is in the
        confirmation block, though blocks 1 and 2 have records.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    record_before(harness, 50, 1)
    record_before(harness, 51, 2)
    report = confirm_experiment(harness.parts, harness.path, sink)
    blocks = {record.planned.block for record in report.records}
    assert blocks == {3}
    assert len(report.records) == 4


def test_the_estimate_counts_the_runs_and_the_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Add the guard's minutes to the confirmation runs' minutes.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means four runs in block 3, and minutes of
        four runs plus two entries of the guard at 20 s an item; a noise
        run on record does not change the count.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    record_before(harness, 100, 1)
    estimate = estimate_confirmation(harness.parts, harness.path)
    runs_minutes = estimate_minutes(harness.rig.deps.experiment, 4)
    assert (estimate.runs, estimate.block) == (4, 3)
    assert estimate.minutes == pytest.approx(runs_minutes + GUARD_MINUTES)


def test_a_finished_confirmation_has_no_runs_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Keep the numbering of the confirmation block stable once it has runs.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means that after a confirmation the estimate
        has no runs left and only the guard's minutes.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    confirm_experiment(harness.parts, harness.path, sink)
    estimate = estimate_confirmation(harness.parts, harness.path)
    assert (estimate.runs, estimate.block) == (0, 3)
    assert estimate.minutes == pytest.approx(GUARD_MINUTES)


def test_confirming_again_does_not_repeat_the_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Resume the confirmation block instead of running it twice.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the second call reports the same four
        runs and the provider got no extra measurement request.
    :rtype: None
    """
    harness = make_harness(tmp_path, monkeypatch)
    first = confirm_experiment(harness.parts, harness.path, sink)
    asked = len(harness.rig.provider.requests)
    again = confirm_experiment(harness.parts, harness.path, sink)
    assert again.records == first.records
    assert len(harness.rig.provider.requests) == asked + GUARD_PROBES
