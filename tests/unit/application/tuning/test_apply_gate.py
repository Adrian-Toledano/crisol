"""Tests for the apply gate and `applied.csv`.

The file is ordered constants, helpers, then tests.
"""

import csv
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.tuning.apply_gate import (
    APPLIED_COLUMNS,
    apply_preset,
    apply_preview,
)
from crisol.application.tuning.tools import (
    ConfirmReport,
    GuardOutcome,
    TuneError,
)
from crisol.domain.models import Preset
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    ConfirmVerdict,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)
from tests.unit.application.tuning.preset_fakes import (
    BASE_ID,
    make_disk,
    make_tools,
)
from tests.unit.application.tuning.test_design_helpers import make_experiment

EXPERIMENT = make_experiment(model=BASE_ID)
CHOSEN = RunSetting(("--flash-attn on",), 8192)
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
GUARD = GuardOutcome("ifeval", 20, 1, 0, 1.0, False)


def record(kind: RunKind, value: float) -> RunRecord:
    """
    Build a measured run with one response.

    :param RunKind kind: BEST or BASELINE.
    :param float value: The `gen_tps` value.
    :returns: The record.
    :rtype: RunRecord
    """
    return RunRecord(
        PlannedRun(1, 3, 0, kind, 1, (0.0, 0.0, 0.0)),
        RunStatus.OK,
        CHOSEN,
        (("gen_tps", value),),
        StartState(40.0, False, 0, False),
        "b1",
        NOW,
        1.0,
    )


def report(passed: bool = True) -> ConfirmReport:
    """
    Build a confirmation report.

    :param bool passed: Whether the verdict passed.
    :returns: The report with two best runs and one baseline run.
    :rtype: ConfirmReport
    """
    failures = () if passed else ("gain too small",)
    return ConfirmReport(
        ConfirmVerdict(passed, failures),
        (
            record(RunKind.BEST, 30.0),
            record(RunKind.BEST, 32.0),
            record(RunKind.BASELINE, 20.0),
        ),
        GUARD,
    )


def test_a_passing_confirmation_previews_the_preset_and_evidence() -> None:
    """
    Show the id, the setting and the numbers that back it.

    :returns: None; a pass means the id and setting are the chosen ones and
        the evidence has the file hash.
    :rtype: None
    """
    preview = apply_preview(EXPERIMENT, "fast", CHOSEN, report())
    assert preview.preset_id == f"{BASE_ID}:fast"
    assert preview.setting == CHOSEN
    assert any(EXPERIMENT.file_hash in line for line in preview.evidence)
    assert any("31" in line and "20" in line for line in preview.evidence)
    assert any("ifeval" in line for line in preview.evidence)


def test_a_failed_confirmation_blocks_the_preview() -> None:
    """
    Refuse without a passing confirmation, naming the failures.

    :returns: None; a pass means a `TuneError` with the failure line.
    :rtype: None
    """
    with pytest.raises(TuneError, match="gain too small"):
        apply_preview(EXPERIMENT, "fast", CHOSEN, report(passed=False))


def test_the_reserved_name_is_refused_in_the_preview() -> None:
    """
    Refuse the scratch name before asking the user.

    :returns: None; a pass means a `TuneError`.
    :rtype: None
    """
    with pytest.raises(TuneError, match="reserved"):
        apply_preview(EXPERIMENT, "tune", CHOSEN, report())


def test_a_bad_name_is_refused_in_the_preview() -> None:
    """
    Refuse an invalid preset name before asking the user.

    :returns: None; a pass means a `TuneError`.
    :rtype: None
    """
    with pytest.raises(TuneError, match="invalid preset name"):
        apply_preview(EXPERIMENT, "no good", CHOSEN, report())


def test_apply_without_a_passing_confirmation_writes_nothing(
    tmp_path: Path,
) -> None:
    """
    Keep the file and the evidence untouched when the gate is closed.

    :returns: None; a pass means a `TuneError`, no write, no csv.
    :rtype: None
    """
    disk = make_disk()
    with pytest.raises(TuneError):
        apply_preset(
            make_tools(disk).edit,
            tmp_path,
            EXPERIMENT,
            "fast",
            CHOSEN,
            report(passed=False),
            NOW,
        )
    assert disk.writes == 0
    assert not (tmp_path / "applied.csv").exists()


def test_apply_writes_the_preset_and_records_the_evidence(
    tmp_path: Path,
) -> None:
    """
    Write the preset, then one row with the hash and the numbers.

    :returns: None; a pass means the preset exists and `applied.csv` has a
        header and one row with the hash, id and flags.
    :rtype: None
    """
    disk = make_disk()
    result = apply_preset(
        make_tools(disk).edit,
        tmp_path,
        EXPERIMENT,
        "fast",
        CHOSEN,
        report(),
        NOW,
    )
    assert result.preset_id == f"{BASE_ID}:fast"
    assert result.applied_csv == tmp_path / "applied.csv"
    assert disk.specs[0].presets == (
        Preset("fast", ("--flash-attn on",), 8192),
    )
    with result.applied_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert tuple(rows[0]) == APPLIED_COLUMNS
    assert len(rows) == 1
    row = rows[0]
    assert row["experiment_hash"] == EXPERIMENT.file_hash
    assert row["preset_id"] == f"{BASE_ID}:fast"
    assert row["flags"] == "--flash-attn on"
    assert row["context_length"] == "8192"
    assert row["applied_at"] == NOW.isoformat()
    assert "ifeval" in row["evidence"]


def test_a_second_apply_adds_a_row_without_a_second_header(
    tmp_path: Path,
) -> None:
    """
    Append, never rewrite, the evidence file.

    :returns: None; a pass means two rows and one header line.
    :rtype: None
    """
    disk = make_disk()
    tools = make_tools(disk).edit
    for name in ("fast", "faster"):
        apply_preset(tools, tmp_path, EXPERIMENT, name, CHOSEN, report(), NOW)
    lines = (tmp_path / "applied.csv").read_text("utf-8").splitlines()
    assert sum(1 for line in lines if line.startswith("applied_at")) == 1
    with (tmp_path / "applied.csv").open(newline="", encoding="utf-8") as h:
        assert len(list(csv.DictReader(h))) == 2


def test_an_existing_preset_is_not_overwritten_and_not_recorded(
    tmp_path: Path,
) -> None:
    """
    Leave no evidence for a preset that was not written.

    :returns: None; a pass means a `TuneError` and no csv.
    :rtype: None
    """
    disk = make_disk()
    tools = make_tools(disk).edit
    apply_preset(
        tools, tmp_path / "a", EXPERIMENT, "fast", CHOSEN, report(), NOW
    )
    with pytest.raises(TuneError):
        apply_preset(
            tools, tmp_path / "b", EXPERIMENT, "fast", CHOSEN, report(), NOW
        )
    assert not (tmp_path / "b" / "applied.csv").exists()


def test_a_report_without_runs_of_both_kinds_is_not_enough() -> None:
    """
    Keep the evidence honest even if the verdict says passed.

    :returns: None; a pass means a `TuneError` when a record is missing
        for the objective.
    :rtype: None
    """
    bare = replace(report(), records=())
    with pytest.raises(TuneError, match="confirmation runs"):
        apply_preview(EXPERIMENT, "fast", CHOSEN, bare)


def test_a_passed_verdict_with_a_guard_loss_is_still_refused() -> None:
    """
    Check the guard again, so a wrong verdict cannot open the gate.

    :returns: None; a pass means a `TuneError` for a loss and for a
        guard that did not run.
    :rtype: None
    """
    lost = replace(GUARD, loss=True)
    with pytest.raises(TuneError, match="quality guard"):
        apply_preview(
            EXPERIMENT, "fast", CHOSEN, replace(report(), guard=lost)
        )
    with pytest.raises(TuneError, match="quality guard"):
        apply_preview(
            EXPERIMENT, "fast", CHOSEN, replace(report(), guard=None)
        )
