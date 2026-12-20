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


def test_every_failure_is_listed_in_the_refusal() -> None:
    """
    Show all the reasons, separated, when the verdict did not pass.

    :returns: None; a pass means the message is the exact line with both
        failures joined by a semicolon.
    :rtype: None
    """
    failed = replace(
        report(), verdict=ConfirmVerdict(False, ("too slow", "too noisy"))
    )
    with pytest.raises(TuneError) as caught:
        apply_preview(EXPERIMENT, "fast", CHOSEN, failed)
    assert str(caught.value) == (
        "the confirmation did not pass: too slow; too noisy"
    )


def test_the_guard_refusal_has_its_exact_message() -> None:
    """
    Say plainly that the guard did not pass.

    :returns: None; a pass means the exact message.
    :rtype: None
    """
    with pytest.raises(TuneError) as caught:
        apply_preview(
            EXPERIMENT, "fast", CHOSEN, replace(report(), guard=None)
        )
    assert str(caught.value) == "the quality guard did not pass"


def test_the_objective_line_names_both_means_and_counts() -> None:
    """
    Spell out the numbers of the objective line.

    :returns: None; a pass means the exact line for two best runs and one
        baseline run.
    :rtype: None
    """
    preview = apply_preview(EXPERIMENT, "fast", CHOSEN, report())
    assert preview.evidence[1] == (
        "confirmation gen_tps: best 31 over 2 runs, baseline 20 over 1 runs"
    )


@pytest.mark.parametrize(
    "kind", [RunKind.BEST, RunKind.BASELINE], ids=["only-best", "only-base"]
)
def test_a_report_with_only_one_kind_is_refused(kind: RunKind) -> None:
    """
    Refuse the evidence when one of the two kinds has no runs.

    :param RunKind kind: The only kind that has a record.
    :returns: None; a pass means a `TuneError` with the exact message.
    :rtype: None
    """
    records = tuple(r for r in report().records if r.planned.kind is kind)
    with pytest.raises(TuneError) as caught:
        apply_preview(
            EXPERIMENT, "fast", CHOSEN, replace(report(), records=records)
        )
    assert str(caught.value) == (
        "the report has no confirmation runs to record"
    )


def test_the_guard_line_gives_the_counts_and_the_p_value() -> None:
    """
    Spell out the guard line with better and worse the right way round.

    :returns: None; a pass means 7 better, 2 worse and p to 3 decimals for
        a p-value, and `n/a` when there is none.
    :rtype: None
    """
    with_p = replace(GUARD, better=7, worse=2, p_value=0.0312)
    without_p = replace(GUARD, p_value=None)
    first = apply_preview(
        EXPERIMENT, "fast", CHOSEN, replace(report(), guard=with_p)
    )
    second = apply_preview(
        EXPERIMENT, "fast", CHOSEN, replace(report(), guard=without_p)
    )
    assert first.evidence[2] == (
        "guard ifeval: 20 items, 7 better, 2 worse, p 0.031"
    )
    assert second.evidence[2].endswith("p n/a")


def test_the_results_folder_is_created_with_its_parents(
    tmp_path: Path,
) -> None:
    """
    Write the evidence even when the results folder does not exist yet.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the nested folder and one row exist.
    :rtype: None
    """
    folder = tmp_path / "one" / "two"
    result = apply_preset(
        make_tools(make_disk()).edit,
        folder,
        EXPERIMENT,
        "fast",
        CHOSEN,
        report(),
        NOW,
    )
    assert result.applied_csv == folder / "applied.csv"
    assert result.applied_csv.exists()


def test_an_empty_applied_file_gets_the_header(tmp_path: Path) -> None:
    """
    Treat a file with no bytes as new.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the first line is the header.
    :rtype: None
    """
    (tmp_path / "applied.csv").write_text("", encoding="utf-8")
    apply_preset(
        make_tools(make_disk()).edit,
        tmp_path,
        EXPERIMENT,
        "fast",
        CHOSEN,
        report(),
        NOW,
    )
    lines = (tmp_path / "applied.csv").read_text("utf-8").splitlines()
    assert lines[0] == ",".join(APPLIED_COLUMNS)
    assert len(lines) > 1


def test_a_setting_without_a_context_leaves_the_cell_empty(
    tmp_path: Path,
) -> None:
    """
    Record no number when the preset keeps the default context.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the `context_length` cell is empty.
    :rtype: None
    """
    bare = RunSetting(("--flash-attn on",), None)
    result = apply_preset(
        make_tools(make_disk()).edit,
        tmp_path,
        EXPERIMENT,
        "fast",
        bare,
        report(),
        NOW,
    )
    with result.applied_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["context_length"] == ""


def test_an_unwritable_evidence_file_says_the_preset_was_written(
    tmp_path: Path,
) -> None:
    """
    Tell the user that only the evidence failed, not the preset.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means a `TuneError` saying the preset was
        written while the evidence could not be saved.
    :rtype: None
    """
    (tmp_path / "applied.csv").mkdir()
    disk = make_disk()
    with pytest.raises(TuneError) as caught:
        apply_preset(
            make_tools(disk).edit,
            tmp_path,
            EXPERIMENT,
            "fast",
            CHOSEN,
            report(),
            NOW,
        )
    message = str(caught.value)
    assert message.startswith(f"the preset {BASE_ID}:fast was written but")
    assert "the evidence could not be saved" in message
    assert disk.writes == 1
