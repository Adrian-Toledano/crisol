"""Tests for the tune tools built from the pieces.

The tools run over the rig of the runner tests: a scripted provider, a
fake sensor and a pretend `models.yaml`. The measured values are constant,
so these tests check the wiring, never the quality of a choice.

The file is ordered functions, then tests.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from crisol.application.model_edit import ModelEditError
from crisol.application.tuning import tune_parts, tune_tools
from crisol.application.tuning.noise_run import worst_corner
from crisol.application.tuning.scratch_preset import find_leftovers
from crisol.application.tuning.store import RunStoreError
from crisol.application.tuning.tools import (
    BlockResult,
    RunEstimate,
    StopReason,
    TuneError,
)
from crisol.application.tuning.tune_tools import NOISE_RUNS
from crisol.config.settings import ConfigError
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.tuning_runs import RunRecord
from tests.unit.application.tuning.tune_tools_support import (
    make_tools_over_rig,
)


def sink(record: RunRecord) -> None:
    """
    Ignore a progress record.

    :param RunRecord record: The record.
    :returns: Nothing.
    :rtype: None
    """
    del record


def test_plan_describes_the_design_and_the_results_folder(
    tmp_path: Path,
) -> None:
    """
    Plan the experiment of the rig.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the plan has runs, none done, and a
        folder under the root.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    report = tools.plan(path)
    assert report.runs_done == 0
    assert report.plan.runs
    assert report.results_dir.parent == tmp_path / "tune"
    assert report.leftover_preset is None
    assert rig.disk.writes == 0


def test_estimate_run_counts_the_next_block(tmp_path: Path) -> None:
    """
    Estimate the first block when none is named.

    :param Path tmp_path: The results root.
    :returns: None. A pass means block 1 and its run count.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    estimate = tools.estimate_run(path, None)
    plan = tools.plan(path).plan
    in_block = [run for run in plan.runs if run.block == 1]
    assert estimate.block == 1
    assert estimate.runs == len(in_block)
    assert estimate.minutes > 0


def test_run_block_records_runs_and_removes_the_scratch_preset(
    tmp_path: Path,
) -> None:
    """
    Run one block, then leave `models.yaml` without the scratch preset.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the block finished, the runs are in the
        file, nothing is left to run in it and no scratch preset remains.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    seen: list[RunRecord] = []
    result = tools.run_block(path, None, None, seen.append)
    assert result.stopped_by is StopReason.FINISHED
    assert result.feasibility is not None
    assert seen == [result.feasibility, *result.done]
    assert len(result.done) > 0
    assert tools.estimate_run(path, result.block).runs == 0
    assert find_leftovers(rig.deps.edit.edit) == ()
    assert tools.plan(path).runs_done == len(seen)


def test_run_block_with_nothing_left_is_an_error(tmp_path: Path) -> None:
    """
    Refuse to run when every block is done.

    :param Path tmp_path: The results root.
    :returns: None. A pass means a TuneError names `tune report`.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    blocks = tools.plan(path).plan.blocks
    for _ in range(blocks):
        tools.run_block(path, None, None, sink)
    with pytest.raises(TuneError, match="tune report"):
        tools.run_block(path, None, None, sink)


def test_estimate_noise_and_run_noise_use_five_baseline_runs(
    tmp_path: Path,
) -> None:
    """
    Run the repeatability baseline up to the fixed count.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the estimate counts them, the run makes
        them and then nothing is missing.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    assert tools.estimate_noise(path).runs == NOISE_RUNS
    report = tools.run_noise(path, sink)
    assert report.runs == NOISE_RUNS
    assert tools.estimate_noise(path).runs == 0
    assert find_leftovers(rig.deps.edit.edit) == ()


def test_report_without_runs_says_to_run_first(tmp_path: Path) -> None:
    """
    Refuse to analyse an experiment that has no runs.

    :param Path tmp_path: The results root.
    :returns: None. A pass means a TuneError names `tune run`.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    with pytest.raises(TuneError, match="tune run"):
        tools.report(path)


def test_confirm_without_runs_says_to_run_first(tmp_path: Path) -> None:
    """
    Refuse to confirm an experiment that has no runs.

    :param Path tmp_path: The results root.
    :returns: None. A pass means a TuneError names `tune run`.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    with pytest.raises(TuneError, match="tune run"):
        tools.confirm(path, sink)


def test_apply_without_a_confirmation_is_refused(tmp_path: Path) -> None:
    """
    Close the apply gate when `tune confirm` never ran.

    :param Path tmp_path: The results root.
    :returns: None. A pass means preview and apply raise and write
        nothing.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    with pytest.raises(TuneError, match="tune confirm"):
        tools.apply_preview(path, "fast")
    with pytest.raises(TuneError, match="tune confirm"):
        tools.apply(path, "fast")
    assert rig.disk.writes == 0


def raiser(error: Exception) -> Callable[..., Any]:
    """
    Build a function that raises an error whatever it is called with.

    :param Exception error: The error.
    :returns: The function.
    :rtype: Callable[..., Any]
    """

    def fail(*arguments: object) -> Any:
        del arguments
        raise error

    return fail


def test_an_explicit_block_runs_even_when_it_is_not_the_next(
    tmp_path: Path,
) -> None:
    """
    Run the block that was named, not the first one with runs left.

    :param Path tmp_path: The results root.
    :returns: None. A pass means block 2 ran first and block 1 is still to
        do.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    result = tools.run_block(path, 2, None, sink)
    assert result.block == 2
    assert {record.planned.block for record in result.done} == {2}
    assert tools.estimate_run(path, None).block == 1
    assert tools.estimate_run(path, 1).runs > 0


def test_estimate_with_every_block_done_is_empty(tmp_path: Path) -> None:
    """
    Report no runs, no minutes and no block once everything ran.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the estimate is zero for the next block.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    for _ in range(tools.plan(path).plan.blocks):
        tools.run_block(path, None, None, sink)
    assert tools.estimate_run(path, None) == RunEstimate(0, 0.0, None)


def test_estimate_confirm_counts_the_confirmation_not_the_noise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Wire `estimate_confirm` to the confirmation estimate.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the confirmation estimate answers and the
        noise estimate is not asked.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    sentinel = RunEstimate(3, 4.5, 9)
    seen: list[Path] = []

    def confirmation(parts: object, given: Path) -> RunEstimate:
        del parts
        seen.append(given)
        return sentinel

    monkeypatch.setattr(tune_tools, "estimate_confirmation", confirmation)
    monkeypatch.setattr(tune_tools, "estimate_noise", raiser(KeyError("no")))
    assert tools.estimate_confirm(path) == sentinel
    assert seen == [path]


@pytest.mark.parametrize("error", [OSError("disk"), RunStoreError("other")])
def test_a_failing_block_becomes_a_tune_error_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Map a file error of a block run to a message and remove the preset.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the run raises.
    :returns: None. A pass means a TuneError with the error text, and the
        scratch preset was cleaned.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    cleaned: list[object] = []
    monkeypatch.setattr(tune_tools, "run_block", raiser(error))
    monkeypatch.setattr(tune_tools, "remove_scratch", cleaned.append)
    with pytest.raises(TuneError) as caught:
        tools.run_block(path, None, None, sink)
    assert str(caught.value) == str(error)
    assert len(cleaned) == 1


@pytest.mark.parametrize("error", [OSError("disk"), RunStoreError("other")])
def test_a_failing_noise_run_becomes_a_tune_error_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Map a file error of a noise run to a message and remove the preset.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the run raises.
    :returns: None. A pass means a TuneError with the error text, and the
        scratch preset was cleaned.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    cleaned: list[object] = []
    monkeypatch.setattr(tune_tools, "run_noise", raiser(error))
    monkeypatch.setattr(tune_tools, "remove_scratch", cleaned.append)
    with pytest.raises(TuneError) as caught:
        tools.run_noise(path, sink)
    assert str(caught.value) == str(error)
    assert len(cleaned) == 1


def test_more_usable_baselines_than_needed_leave_nothing_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Never report a negative count of missing noise runs.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means 9 baselines give 0 runs and 0 minutes.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    monkeypatch.setattr(tune_tools, "usable_baselines", lambda _r: 9)
    estimate = tools.estimate_noise(path)
    assert (estimate.runs, estimate.minutes, estimate.block) == (0, 0.0, None)


@pytest.mark.parametrize("error", [ConfigError("bad"), OSError("disk")])
def test_plan_ignores_a_leftover_search_that_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Plan without a leftover when `models.yaml` cannot be searched.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the search raises.
    :returns: None. A pass means the plan has no leftover preset.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    monkeypatch.setattr(tune_tools, "find_leftovers", raiser(error))
    assert tools.plan(path).leftover_preset is None


def test_plan_names_the_first_leftover_preset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Report the first scratch preset a crash left behind.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the first of two leftovers is named.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    found = ("a:tune", "b:tune")
    monkeypatch.setattr(tune_tools, "find_leftovers", lambda _edit: found)
    assert tools.plan(path).leftover_preset == "a:tune"


@pytest.mark.parametrize(
    "error", [ModelEditError("x"), ConfigError("y"), OSError("z")]
)
def test_a_scratch_that_cannot_be_removed_keeps_the_run_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """
    Return what a run did even when the cleanup fails.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Exception error: What the cleanup raises.
    :returns: None. A pass means the block finished with its runs, and
        the noise run gave its five runs.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    monkeypatch.setattr(tune_parts, "clean_scratch", raiser(error))
    result = tools.run_block(path, 1, None, sink)
    assert result.stopped_by is StopReason.FINISHED
    assert len(result.done) > 0
    assert tools.run_noise(path, sink).runs == NOISE_RUNS


def test_the_first_block_starts_with_the_worst_corner(tmp_path: Path) -> None:
    """
    Run the corner most likely not to fit before the rest of the block.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the worst corner is the first record
        shown, it is named in the result apart from the block's runs, and
        no run was done twice.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    plan = tools.plan(path).plan
    worst = worst_corner(rig.deps, plan)
    seen: list[RunRecord] = []
    result = tools.run_block(path, None, None, seen.append)
    assert seen[0].planned == worst
    assert result.feasibility is not None
    assert result.feasibility.planned == worst
    assert result.feasibility not in result.done
    orders = [record.planned.order for record in seen]
    assert len(orders) == len(set(orders))
    assert result.stopped_by is StopReason.FINISHED
    assert result.remaining == 0


def test_the_worst_corner_is_run_once_for_the_whole_experiment(
    tmp_path: Path,
) -> None:
    """
    Skip the check once the worst corner has a record.

    :param Path tmp_path: The results root.
    :returns: None. A pass means only the first call checks it, and after
        every block each planned run has exactly one record.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    plan = tools.plan(path).plan
    results = [
        tools.run_block(path, None, None, sink) for _ in range(plan.blocks)
    ]
    assert [r.feasibility is not None for r in results] == [
        True,
        *[False] * (plan.blocks - 1),
    ]
    assert tools.plan(path).runs_done == len(plan.runs)


def test_a_worst_corner_that_cannot_run_stops_before_the_block(
    tmp_path: Path,
) -> None:
    """
    Fail in one run, not in the middle of a block.

    :param Path tmp_path: The results root.
    :returns: None. A pass means a TuneError names the worst corner and
        the cause, only that run was recorded and shown, and the scratch
        preset is gone.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    rig.provider.error = ProviderUnavailable("out of memory")
    seen: list[RunRecord] = []
    with pytest.raises(TuneError, match=r"worst corner.*out of memory"):
        tools.run_block(path, None, None, seen.append)
    assert len(seen) == 1
    assert tools.plan(path).runs_done == 1
    assert find_leftovers(rig.deps.edit.edit) == ()


def test_estimates_and_the_noise_report_carry_the_expected_responses(
    tmp_path: Path,
) -> None:
    """
    Hand the names of the responses the experiment asked for to the CLI.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the run estimate, the noise estimate and
        the noise report each name the experiment's responses, so a
        response nobody measured can be called unavailable.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    wanted = rig.deps.experiment.responses
    assert wanted
    assert tools.estimate_run(path, None).responses == wanted
    assert tools.estimate_noise(path).responses == wanted
    assert tools.run_noise(path, sink).responses == wanted


def test_the_tools_hand_their_arguments_to_the_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Pass the block, the budget, the path and the preset name on.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the block run saw block 2 and 12.5
        minutes, and the apply preview and the apply saw the path and the
        name.
    :rtype: None
    """
    tools, _rig, path = make_tools_over_rig(tmp_path)
    blocks: list[tuple[int, float | None]] = []
    named: list[tuple[str, Path, str]] = []

    def run_block(
        deps: object,
        plan: object,
        block: int,
        max_minutes: float | None,
        on_progress: object,
    ) -> BlockResult:
        del deps, plan, on_progress
        blocks.append((block, max_minutes))
        return BlockResult(block, (), 0, StopReason.FINISHED)

    def previewing(parts: object, given: Path, name: str) -> object:
        del parts
        named.append(("preview", given, name))
        return None

    def applying(parts: object, given: Path, name: str) -> object:
        del parts
        named.append(("apply", given, name))
        return None

    monkeypatch.setattr(tune_tools, "run_block", run_block)
    monkeypatch.setattr(tune_tools, "preview_apply", previewing)
    monkeypatch.setattr(tune_tools, "apply_confirmed", applying)
    tools.run_block(path, 2, 12.5, sink)
    tools.apply_preview(path, "fast")
    tools.apply(path, "quick")
    assert blocks == [(2, 12.5)]
    assert named == [("preview", path, "fast"), ("apply", path, "quick")]


def test_the_messages_of_the_run_tool_are_exact(tmp_path: Path) -> None:
    """
    Say which command to run next when nothing is left, or the corner
    failed.

    :param Path tmp_path: The results root.
    :returns: None. A pass means both messages are word for word.
    :rtype: None
    """
    tools, rig, path = make_tools_over_rig(tmp_path)
    rig.provider.error = ProviderUnavailable("out of memory")
    with pytest.raises(TuneError) as failed:
        tools.run_block(path, None, None, sink)
    assert str(failed.value).endswith(
        "It is recorded; run the same command to go on without it, or "
        "change the design."
    )
    rig.provider.error = None
    for _ in range(tools.plan(path).plan.blocks):
        tools.run_block(path, None, None, sink)
    with pytest.raises(TuneError) as done:
        tools.run_block(path, None, None, sink)
    assert str(done.value) == (
        "every block is done: run `crisol tune report` for the analysis"
    )
