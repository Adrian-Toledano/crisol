"""Save and read the result of `tune confirm` (Phase 7).

`tune apply` is a separate command, so the verdict and the quality guard
must outlive the confirm run. They go in `confirm.json` in the results
folder (the folder is named by the experiment file hash, so a changed file
never reads an old confirmation). The runs themselves are already in
`runs.csv`; the file only names the block that holds them.

The file is ordered constants, classes, then functions.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from crisol.application.tuning.tools import GuardOutcome, TuneError
from crisol.domain.tuning_runs import ConfirmVerdict

CONFIRM_FILE = "confirm.json"


@dataclass(frozen=True, slots=True)
class StoredConfirmation:
    """
    What `confirm.json` holds.

    :ivar int block: The block of `runs.csv` that holds the confirmation
        runs.
    :ivar ConfirmVerdict verdict: The verdict.
    :ivar GuardOutcome | None guard: The quality guard, or None when it
        was not reached.
    """

    block: int
    verdict: ConfirmVerdict
    guard: GuardOutcome | None


def save_confirmation(
    results_dir: Path,
    block: int,
    verdict: ConfirmVerdict,
    guard: GuardOutcome | None,
) -> None:
    """
    Write `confirm.json`, replacing an older one.

    :param Path results_dir: The experiment's results folder.
    :param int block: The block of the confirmation runs.
    :param ConfirmVerdict verdict: The verdict.
    :param GuardOutcome | None guard: The quality guard, or None.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    document = {
        "block": block,
        "passed": verdict.passed,
        "failures": list(verdict.failures),
        "guard": None if guard is None else guard_document(guard),
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2)
    (results_dir / CONFIRM_FILE).write_text(text, encoding="utf-8")


def guard_document(guard: GuardOutcome) -> dict[str, object]:
    """
    Turn a guard outcome into plain JSON values.

    :param GuardOutcome guard: The outcome.
    :returns: The fields by name.
    :rtype: dict[str, object]
    """
    return {
        "suite": guard.suite,
        "items": guard.items,
        "better": guard.better,
        "worse": guard.worse,
        "p_value": guard.p_value,
        "loss": guard.loss,
    }


def load_confirmation(results_dir: Path) -> StoredConfirmation:
    """
    Read `confirm.json`.

    :param Path results_dir: The experiment's results folder.
    :returns: The saved confirmation.
    :rtype: StoredConfirmation
    :raises TuneError: If there is no file (the message says to run
        `crisol tune confirm`) or it cannot be read.
    """
    path = results_dir / CONFIRM_FILE
    if not path.is_file():
        raise TuneError("no confirmation yet: run `crisol tune confirm` first")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return stored_from(document)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise TuneError(f"cannot read {path}: {error}") from error


def stored_from(document: dict[str, object]) -> StoredConfirmation:
    """
    Build the confirmation from its JSON document.

    :param dict[str, object] document: The decoded file.
    :returns: The confirmation.
    :rtype: StoredConfirmation
    :raises KeyError: If a field is missing.
    :raises TypeError: If a field has the wrong type.
    :raises ValueError: If a value is invalid.
    """
    failures = document["failures"]
    guard = document["guard"]
    if not isinstance(failures, list):
        raise TypeError("failures must be a list")
    return StoredConfirmation(
        block=int(str(document["block"])),
        verdict=ConfirmVerdict(
            bool(document["passed"]), tuple(str(f) for f in failures)
        ),
        guard=guard_from(guard),
    )


def guard_from(value: object) -> GuardOutcome | None:
    """
    Build a guard outcome from its JSON value.

    :param object value: The decoded value: None or an object.
    :returns: The outcome, or None.
    :rtype: GuardOutcome | None
    :raises TypeError: If the value is neither None nor an object.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError("guard must be an object")
    p_value = value["p_value"]
    return GuardOutcome(
        suite=str(value["suite"]),
        items=int(value["items"]),
        better=int(value["better"]),
        worse=int(value["worse"]),
        p_value=None if p_value is None else float(p_value),
        loss=bool(value["loss"]),
    )
