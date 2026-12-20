"""The apply service: a passing confirmation to a preset (Phase 7).

`preview_apply` and `apply_confirmed` are the callables behind `crisol tune
apply`. They read the confirmation that `tune confirm` saved and the
confirmation runs in `runs.csv`, and hand them to the apply gate. The
setting written is the one the confirmation runs were measured at, so what
is applied is what was confirmed, even if a later `tune choose` differs.

The file is ordered functions only.
"""

from pathlib import Path

from crisol.application.tuning.apply_gate import (
    apply_preset,
    apply_preview,
    check_gate,
)
from crisol.application.tuning.confirm_store import load_confirmation
from crisol.application.tuning.plan_service import (
    load_experiment_file,
    read_records,
    results_dir,
)
from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    ConfirmReport,
    TuneError,
)
from crisol.application.tuning.tune_parts import TuneParts
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import RunKind, RunRecord


def preview_apply(parts: TuneParts, path: Path, name: str) -> ApplyPreview:
    """
    Show what `tune apply` would write.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param str name: The new preset name.
    :returns: The preset id, its setting and its evidence.
    :rtype: ApplyPreview
    :raises TuneError: If there is no passing confirmation, or the name is
        reserved or invalid.
    """
    experiment, _, setting, report = confirmed(parts, path)
    return apply_preview(experiment, name, setting, report)


def apply_confirmed(parts: TuneParts, path: Path, name: str) -> ApplyResult:
    """
    Write the preset a passing confirmation backs, and record why.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :param str name: The new preset name.
    :returns: The preset id and the evidence file.
    :rtype: ApplyResult
    :raises TuneError: If the gate is closed, the preset exists, or a file
        cannot be written.
    """
    experiment, folder, setting, report = confirmed(parts, path)
    return apply_preset(
        parts.named_edit,
        folder,
        experiment,
        name,
        setting,
        report,
        parts.now(),
    )


def confirmed(
    parts: TuneParts, path: Path
) -> tuple[Experiment, Path, RunSetting, ConfirmReport]:
    """
    Gather the saved confirmation and the setting it measured.

    :param TuneParts parts: The parts.
    :param Path path: The experiment file.
    :returns: The experiment, its results folder, the confirmed setting
        and the confirmation report.
    :rtype: tuple[Experiment, Path, RunSetting, ConfirmReport]
    :raises TuneError: If nothing was confirmed, or the confirmation did
        not pass (the failures are listed), or its runs disagree.
    """
    experiment = load_experiment_file(parts.source, path)
    folder = results_dir(parts.source, experiment)
    stored = load_confirmation(folder)
    records = tuple(
        record
        for record in read_records(parts.source, experiment)
        if record.planned.block == stored.block
    )
    report = ConfirmReport(stored.verdict, records, stored.guard)
    check_gate(report)
    return experiment, folder, confirmed_setting(records), report


def confirmed_setting(records: tuple[RunRecord, ...]) -> RunSetting:
    """
    Read the setting the usable confirmation runs of the best point used.

    :param tuple[RunRecord, ...] records: The confirmation block.
    :returns: The one setting they share.
    :rtype: RunSetting
    :raises TuneError: If there is none, or the runs used different ones.
    """
    found = {
        record.setting
        for record in records
        if record.planned.kind is RunKind.BEST and record.usable
    }
    if len(found) != 1:
        raise TuneError(
            "the confirmation runs do not share one setting: run "
            "`crisol tune confirm` again"
        )
    return found.pop()
