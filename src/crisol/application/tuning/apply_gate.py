"""The apply gate: no preset without a passing confirmation.

`apply_preview` is what `tune apply` shows before it asks; it refuses when
the confirmation did not pass. `apply_preset` checks the gate again,
writes the preset through `named_preset` and then adds one row to
`applied.csv` in the results folder: the file hash and the confirmation
numbers that back the preset (plan, "Where the evidence lives"). A preset
that was not written leaves no row.

The file is ordered constants, functions.
"""

import csv
import io
from datetime import datetime
from pathlib import Path

from crisol.application.model_edit import EditTools
from crisol.application.tuning.measured import response_mean
from crisol.application.tuning.named_preset import write_named_preset
from crisol.application.tuning.scratch_preset import SCRATCH_NAME
from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    ConfirmReport,
    GuardOutcome,
    TuneError,
)
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import RunKind

APPLIED_FILE = "applied.csv"
APPLIED_COLUMNS = (
    "applied_at",
    "experiment_hash",
    "preset_id",
    "flags",
    "context_length",
    "evidence",
)
LINE_SEPARATOR = "\n"


def apply_preview(
    experiment: Experiment,
    name: str,
    setting: RunSetting,
    report: ConfirmReport,
) -> ApplyPreview:
    """
    Check the gate and describe what would be written.

    :param Experiment experiment: The experiment.
    :param str name: The new preset name.
    :param RunSetting setting: The chosen flags and context.
    :param ConfirmReport report: The confirmation that backs it.
    :returns: The preset id, its setting and the evidence lines.
    :rtype: ApplyPreview
    :raises TuneError: If the confirmation did not pass, the guard did not
        run or found a loss, or the name is reserved or invalid.
    """
    check_gate(report)
    preset_id = preset_id_of(experiment.model, name)
    return ApplyPreview(preset_id, setting, evidence_lines(experiment, report))


def apply_preset(
    edit: EditTools,
    results_dir: Path,
    experiment: Experiment,
    name: str,
    setting: RunSetting,
    report: ConfirmReport,
    now: datetime,
) -> ApplyResult:
    """
    Write the preset and record the evidence behind it.

    :param EditTools edit: The model file work.
    :param Path results_dir: The experiment's results folder.
    :param Experiment experiment: The experiment.
    :param str name: The new preset name.
    :param RunSetting setting: The chosen flags and context.
    :param ConfirmReport report: The confirmation that backs it.
    :param datetime now: When the preset is applied.
    :returns: The preset id and the evidence file.
    :rtype: ApplyResult
    :raises TuneError: If the gate is closed, the preset cannot be
        written, or the evidence cannot be saved (the message says the
        preset was written).
    """
    preview = apply_preview(experiment, name, setting, report)
    write_named_preset(edit, experiment.model, name, setting)
    path = results_dir / APPLIED_FILE
    try:
        append_applied(path, experiment, preview, now)
    except OSError as error:
        raise TuneError(
            f"the preset {preview.preset_id} was written but the evidence "
            f"could not be saved: {error}"
        ) from error
    return ApplyResult(preview.preset_id, path)


def check_gate(report: ConfirmReport) -> None:
    """
    Refuse unless the confirmation passed and the guard saw no loss.

    :param ConfirmReport report: The confirmation.
    :returns: Nothing.
    :rtype: None
    :raises TuneError: With the failures when the verdict did not pass, or
        when the guard is missing or found a loss.
    """
    if not report.verdict.passed:
        reasons = "; ".join(report.verdict.failures)
        raise TuneError(f"the confirmation did not pass: {reasons}")
    if report.guard is None or report.guard.loss:
        raise TuneError("the quality guard did not pass")


def preset_id_of(model: str, name: str) -> str:
    """
    Build and check the id of the preset to write.

    :param str model: The base model id.
    :param str name: The preset name.
    :returns: `<model>:<name>`.
    :rtype: str
    :raises TuneError: If the name is reserved or invalid.
    """
    if name == SCRATCH_NAME:
        raise TuneError(f"the preset name '{name}' is reserved for tuning")
    try:
        return str(ModelId(model, name))
    except ValueError as error:
        raise TuneError(f"invalid preset name: {error}") from error


def evidence_lines(
    experiment: Experiment, report: ConfirmReport
) -> tuple[str, ...]:
    """
    List the lines that say why the preset may be written.

    :param Experiment experiment: The experiment.
    :param ConfirmReport report: The passed confirmation.
    :returns: The file hash, the objective of the best point against the
        baseline, and the guard counts.
    :rtype: tuple[str, ...]
    """
    return (
        f"experiment file hash {experiment.file_hash}",
        objective_line(experiment, report),
        *guard_lines(report.guard),
    )


def objective_line(experiment: Experiment, report: ConfirmReport) -> str:
    """
    Describe the objective of the confirmation runs.

    :param Experiment experiment: The experiment.
    :param ConfirmReport report: The confirmation.
    :returns: Mean of the best runs and of the baseline runs.
    :rtype: str
    :raises TuneError: If either kind has no measured value.
    """
    response = experiment.objective.response
    best = tuple(r for r in report.records if r.planned.kind is RunKind.BEST)
    base = tuple(
        r for r in report.records if r.planned.kind is RunKind.BASELINE
    )
    mine = response_mean(best, response)
    theirs = response_mean(base, response)
    if mine is None or theirs is None:
        raise TuneError("the report has no confirmation runs to record")
    return (
        f"confirmation {response}: best {mine:g} over {len(best)} runs, "
        f"baseline {theirs:g} over {len(base)} runs"
    )


def guard_lines(guard: GuardOutcome | None) -> tuple[str, ...]:
    """
    Describe the quality guard result.

    :param GuardOutcome | None guard: The outcome.
    :returns: One line, or none when the guard did not run.
    :rtype: tuple[str, ...]
    """
    if guard is None:
        return ()
    p_text = "n/a" if guard.p_value is None else f"{guard.p_value:.3f}"
    return (
        f"guard {guard.suite}: {guard.items} items, {guard.better} better, "
        f"{guard.worse} worse, p {p_text}",
    )


def append_applied(
    path: Path,
    experiment: Experiment,
    preview: ApplyPreview,
    now: datetime,
) -> None:
    """
    Add one row to `applied.csv`, with the header when the file is new.

    :param Path path: The `applied.csv` file.
    :param Experiment experiment: The experiment.
    :param ApplyPreview preview: What was written.
    :param datetime now: When it was written.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    out = io.StringIO()
    writer = csv.writer(out)
    if is_new:
        writer.writerow(APPLIED_COLUMNS)
    setting = preview.setting
    writer.writerow(
        (
            now.isoformat(),
            experiment.file_hash,
            preview.preset_id,
            LINE_SEPARATOR.join(setting.flags),
            "" if setting.context_length is None else setting.context_length,
            LINE_SEPARATOR.join(preview.evidence),
        )
    )
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write(out.getvalue())
