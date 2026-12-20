"""Tests for the apply service: which setting a confirmation backs.

The confirmation and its runs are written to a temporary results folder;
no model file of the user's is touched.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.tuning.apply_service import (
    apply_confirmed,
    preview_apply,
)
from crisol.application.tuning.confirm_store import save_confirmation
from crisol.application.tuning.plan_service import (
    RUNS_NAME,
    ExperimentSource,
    results_dir,
)
from crisol.application.tuning.store import append_run
from crisol.application.tuning.tools import GuardOutcome, TuneError
from crisol.application.tuning.tune_parts import TuneParts
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import (
    ConfirmVerdict,
    PlannedRun,
    RunKind,
    RunStatus,
)
from tests.unit.application.tuning.preset_fakes import (
    BASE_ID,
    Disk,
    make_disk,
    make_tools,
)
from tests.unit.application.tuning.store_support import (
    make_experiment,
    make_record,
)

BEST = RunSetting(("--cache-type-k q8_0",), 4096)
OTHER_BEST = RunSetting(("--cache-type-k q4_0",), 2048)
BASELINE = RunSetting((), 8192)
GUARD = GuardOutcome("ifeval", 20, 0, 0, None, False)
CONFIRM_BLOCK = 3


def parts_for(
    tmp_path: Path, experiment: Experiment
) -> tuple[TuneParts, Disk]:
    """
    Build the parts over a temporary results root and a pretend models file.

    :param Path tmp_path: The results root.
    :param Experiment experiment: The experiment the loader returns.
    :returns: The parts and the disk.
    :rtype: tuple[TuneParts, Disk]
    """
    disk = make_disk()
    parts = TuneParts(
        source=ExperimentSource(lambda _path: experiment, tmp_path),
        make_deps=lambda *_args: pytest.fail("no run expected"),
        named_edit=make_tools(disk).edit,
        guard_items=lambda *_args: (),
        now=lambda: datetime(2026, 12, 20, tzinfo=UTC),
    )
    return parts, disk


def folder_of(tmp_path: Path, experiment: Experiment) -> Path:
    """
    Name the results folder of the experiment.

    :param Path tmp_path: The results root.
    :param Experiment experiment: The experiment.
    :returns: The folder, created.
    :rtype: Path
    """
    folder = results_dir(
        ExperimentSource(lambda _p: experiment, tmp_path), experiment
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_run(
    folder: Path,
    experiment: Experiment,
    order: int,
    block: int,
    kind: RunKind,
    setting: RunSetting,
    status: RunStatus = RunStatus.OK,
) -> None:
    """
    Append one run to `runs.csv`.

    :param Path folder: The results folder.
    :param Experiment experiment: The experiment.
    :param int order: The run order.
    :param int block: The block of the run.
    :param RunKind kind: What the run is for.
    :param RunSetting setting: The setting it ran at.
    :param RunStatus status: How it ended.
    :returns: Nothing.
    :rtype: None
    """
    base = make_record(order, status, block)
    planned = PlannedRun(order, block, 0, kind, 1, (0.0, 0.0))
    record = replace(base, planned=planned, setting=setting)
    append_run(folder / RUNS_NAME, experiment, record)


def confirmed(
    tmp_path: Path,
) -> tuple[TuneParts, Disk, Experiment, Path]:
    """
    Save a passing confirmation of block 3 with no runs yet.

    :param Path tmp_path: The results root.
    :returns: The parts, the disk, the experiment and its folder.
    :rtype: tuple[TuneParts, Disk, Experiment, Path]
    """
    experiment = make_experiment(model=BASE_ID)
    parts, disk = parts_for(tmp_path, experiment)
    folder = folder_of(tmp_path, experiment)
    verdict = ConfirmVerdict(True, ())
    save_confirmation(folder, CONFIRM_BLOCK, verdict, GUARD)
    return parts, disk, experiment, folder


def test_the_best_setting_is_previewed_not_the_baseline(
    tmp_path: Path,
) -> None:
    """
    Preview the setting of the best runs when baseline runs differ.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the preview carries the best setting.
    :rtype: None
    """
    parts, _disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 1, 3, RunKind.BASELINE, BASELINE)
    write_run(folder, experiment, 2, 3, RunKind.BEST, BEST)
    write_run(folder, experiment, 3, 3, RunKind.BEST, BEST)
    preview = preview_apply(parts, tmp_path / "e.yaml", "fast")
    assert preview.setting == BEST
    assert preview.preset_id == f"{BASE_ID}:fast"


def test_apply_writes_the_best_setting_to_the_models_file(
    tmp_path: Path,
) -> None:
    """
    Write a preset that carries the best flags and context.

    :param Path tmp_path: The results root.
    :returns: None. A pass means one write, the result names the preset
        and the evidence file exists.
    :rtype: None
    """
    parts, disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 1, 3, RunKind.BASELINE, BASELINE)
    write_run(folder, experiment, 2, 3, RunKind.BEST, BEST)
    result = apply_confirmed(parts, tmp_path / "e.yaml", "fast")
    assert result.preset_id == f"{BASE_ID}:fast"
    assert result.applied_csv.is_file()
    assert disk.writes == 1
    preset = disk.specs[0].presets[0]
    assert preset.flags == BEST.flags
    assert preset.context_length == BEST.context_length


def test_best_runs_at_two_settings_are_refused(tmp_path: Path) -> None:
    """
    Refuse a confirmation whose best runs used different settings.

    :param Path tmp_path: The results root.
    :returns: None. A pass means preview and apply both raise the "do not
        share one setting" error and write nothing.
    :rtype: None
    """
    parts, disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 1, 3, RunKind.BEST, BEST)
    write_run(folder, experiment, 2, 3, RunKind.BEST, OTHER_BEST)
    for call in (preview_apply, apply_confirmed):
        with pytest.raises(TuneError) as caught:
            call(parts, tmp_path / "e.yaml", "fast")
        assert str(caught.value) == (
            "the confirmation runs do not share one setting: run "
            "`crisol tune confirm` again"
        )
    assert disk.writes == 0


def test_a_confirmation_without_a_usable_best_run_is_refused(
    tmp_path: Path,
) -> None:
    """
    Refuse when no best run of the block is usable.

    :param Path tmp_path: The results root.
    :returns: None. A pass means a block with only a baseline and a failed
        best run raises the "do not share one setting" error.
    :rtype: None
    """
    parts, _disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 1, 3, RunKind.BASELINE, BASELINE)
    write_run(folder, experiment, 2, 3, RunKind.BEST, BEST, RunStatus.FAILED)
    with pytest.raises(TuneError, match="do not share one setting"):
        preview_apply(parts, tmp_path / "e.yaml", "fast")


def test_a_failed_best_run_does_not_count_toward_the_setting(
    tmp_path: Path,
) -> None:
    """
    Ignore a failed best run that used another setting.

    :param Path tmp_path: The results root.
    :returns: None. A pass means the usable best run decides.
    :rtype: None
    """
    parts, _disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 9, 3, RunKind.BASELINE, BASELINE)
    write_run(folder, experiment, 1, 3, RunKind.BEST, BEST)
    write_run(
        folder, experiment, 2, 3, RunKind.BEST, OTHER_BEST, RunStatus.FAILED
    )
    assert preview_apply(parts, tmp_path / "e.yaml", "fast").setting == BEST


def test_best_runs_of_other_blocks_are_ignored(tmp_path: Path) -> None:
    """
    Read only the block the confirmation names.

    :param Path tmp_path: The results root.
    :returns: None. A pass means best runs of blocks 1 and 4 at another
        setting do not change the preview.
    :rtype: None
    """
    parts, _disk, experiment, folder = confirmed(tmp_path)
    write_run(folder, experiment, 9, 3, RunKind.BASELINE, BASELINE)
    write_run(folder, experiment, 1, 1, RunKind.BEST, OTHER_BEST)
    write_run(folder, experiment, 2, 3, RunKind.BEST, BEST)
    write_run(folder, experiment, 3, 4, RunKind.BEST, OTHER_BEST)
    assert preview_apply(parts, tmp_path / "e.yaml", "fast").setting == BEST


def test_a_failed_confirmation_stays_closed(tmp_path: Path) -> None:
    """
    Keep the gate shut when the saved verdict did not pass.

    :param Path tmp_path: The results root.
    :returns: None. A pass means preview and apply raise the failures and
        nothing is written.
    :rtype: None
    """
    parts, disk, experiment, folder = confirmed(tmp_path)
    save_confirmation(
        folder, CONFIRM_BLOCK, ConfirmVerdict(False, ("too slow",)), GUARD
    )
    write_run(folder, experiment, 1, 3, RunKind.BEST, BEST)
    for call in (preview_apply, apply_confirmed):
        with pytest.raises(TuneError, match="too slow"):
            call(parts, tmp_path / "e.yaml", "fast")
    assert disk.writes == 0
