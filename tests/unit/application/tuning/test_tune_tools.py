"""Tests for the tune tools built from the pieces.

The tools run over the rig of the runner tests: a scripted provider, a
fake sensor and a pretend `models.yaml`. The measured values are constant,
so these tests check the wiring, never the quality of a choice.

The file is ordered functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.tuning.scratch_preset import find_leftovers
from crisol.application.tuning.tools import StopReason, TuneError
from crisol.application.tuning.tune_tools import NOISE_RUNS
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
    assert len(seen) == len(result.done) > 0
    assert tools.estimate_run(path, result.block).runs == 0
    assert find_leftovers(rig.deps.edit.edit) == ()
    assert tools.plan(path).runs_done == len(result.done)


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
