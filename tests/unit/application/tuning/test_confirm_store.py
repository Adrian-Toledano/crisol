"""Tests for the saved confirmation that `tune apply` reads back.

The file is ordered constants, then tests.
"""

import json
from pathlib import Path

import pytest

from crisol.application.tuning.confirm_store import (
    CONFIRM_FILE,
    StoredConfirmation,
    load_confirmation,
    save_confirmation,
)
from crisol.application.tuning.tools import GuardOutcome, TuneError
from crisol.domain.tuning_runs import ConfirmVerdict

GUARD = GuardOutcome("ifeval", 20, 1, 2, 0.5, False)


def test_a_saved_confirmation_is_read_back_equal(tmp_path: Path) -> None:
    """
    Round-trip the block, the verdict and the guard.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the loaded value equals the saved one.
    :rtype: None
    """
    verdict = ConfirmVerdict(False, ("a", "b"))
    save_confirmation(tmp_path, 3, verdict, GUARD)
    assert load_confirmation(tmp_path) == StoredConfirmation(3, verdict, GUARD)


def test_a_missing_guard_is_kept_as_none(tmp_path: Path) -> None:
    """
    Round-trip a confirmation whose guard did not run.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the guard stays None.
    :rtype: None
    """
    save_confirmation(tmp_path, 2, ConfirmVerdict(True, ()), None)
    assert load_confirmation(tmp_path).guard is None


def test_no_file_says_to_confirm_first(tmp_path: Path) -> None:
    """
    Refuse to load when no confirmation was saved.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the message names `tune confirm`.
    :rtype: None
    """
    with pytest.raises(TuneError, match="tune confirm"):
        load_confirmation(tmp_path)


def test_a_broken_file_is_a_tune_error(tmp_path: Path) -> None:
    """
    Turn an unreadable file into a message, not a traceback.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means a TuneError names the file.
    :rtype: None
    """
    (tmp_path / CONFIRM_FILE).write_text("{", encoding="utf-8")
    with pytest.raises(TuneError, match=CONFIRM_FILE):
        load_confirmation(tmp_path)


def test_a_guard_loss_survives_the_round_trip(tmp_path: Path) -> None:
    """
    Keep the loss flag of the guard when it is true.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the loaded guard has `loss` true.
    :rtype: None
    """
    lost = GuardOutcome("ifeval", 20, 0, 8, 0.01, True)
    save_confirmation(tmp_path, 1, ConfirmVerdict(False, ("x",)), lost)
    assert load_confirmation(tmp_path).guard == lost


def test_a_missing_guard_and_an_empty_p_value_round_trip(
    tmp_path: Path,
) -> None:
    """
    Keep a guard with no p-value, and a verdict that passed.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the p-value stays None and the verdict
        passed with no failures.
    :rtype: None
    """
    guard = GuardOutcome("gsm8k", 5, 0, 0, None, False)
    save_confirmation(tmp_path, 4, ConfirmVerdict(True, ()), guard)
    stored = load_confirmation(tmp_path)
    assert stored == StoredConfirmation(4, ConfirmVerdict(True, ()), guard)


def test_saving_creates_the_results_folder(tmp_path: Path) -> None:
    """
    Make the folder when it does not exist yet.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the file lands in the new nested folder.
    :rtype: None
    """
    folder = tmp_path / "a" / "b"
    save_confirmation(folder, 1, ConfirmVerdict(True, ()), None)
    assert (folder / CONFIRM_FILE).is_file()


def good_document() -> dict[str, object]:
    """
    Build a valid `confirm.json` document.

    :returns: The fields by name.
    :rtype: dict[str, object]
    """
    return {"block": 2, "passed": True, "failures": [], "guard": None}


def broken_documents() -> list[dict[str, object]]:
    """
    Build documents that each break one rule of the file.

    :returns: The documents.
    :rtype: list[dict[str, object]]
    """
    broken = [
        {key: value for key, value in good_document().items() if key != name}
        for name in ("block", "passed", "failures", "guard")
    ]
    broken.append({**good_document(), "failures": "oops"})
    broken.append({**good_document(), "guard": "oops"})
    broken.append({**good_document(), "block": "two"})
    broken.append({**good_document(), "block": None})
    broken.append({**good_document(), "guard": {"suite": "ifeval"}})
    return broken


@pytest.mark.parametrize("document", broken_documents())
def test_a_document_that_breaks_a_rule_is_a_tune_error(
    tmp_path: Path, document: dict[str, object]
) -> None:
    """
    Turn each malformed document into a message that names the file.

    :param Path tmp_path: The results folder.
    :param dict[str, object] document: The malformed document.
    :returns: None. A pass means a TuneError names the file.
    :rtype: None
    """
    path = tmp_path / CONFIRM_FILE
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TuneError, match=CONFIRM_FILE):
        load_confirmation(tmp_path)


def test_a_valid_document_loads(tmp_path: Path) -> None:
    """
    Load the base document the broken ones are made from.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means block 2, passed, no guard.
    :rtype: None
    """
    path = tmp_path / CONFIRM_FILE
    path.write_text(json.dumps(good_document()), encoding="utf-8")
    stored = load_confirmation(tmp_path)
    assert stored == StoredConfirmation(2, ConfirmVerdict(True, ()), None)


def test_a_file_that_is_not_json_names_the_file(tmp_path: Path) -> None:
    """
    Read a file of plain text as an unreadable confirmation.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means the message holds the file path.
    :rtype: None
    """
    (tmp_path / CONFIRM_FILE).write_text("not json at all", encoding="utf-8")
    with pytest.raises(TuneError) as caught:
        load_confirmation(tmp_path)
    assert str(caught.value).startswith(f"cannot read {tmp_path}")


def test_the_message_names_the_field_with_the_wrong_type(
    tmp_path: Path,
) -> None:
    """
    Say which field has the wrong type.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means each message names its field.
    :rtype: None
    """
    path = tmp_path / CONFIRM_FILE
    for field, words in (
        ("failures", "failures must be a list"),
        ("guard", "guard must be an object"),
    ):
        document = {**good_document(), field: "oops"}
        path.write_text(json.dumps(document), encoding="utf-8")
        with pytest.raises(TuneError, match=words):
            load_confirmation(tmp_path)
    document = {**good_document(), "guard": 3}
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TuneError, match="guard must be an object"):
        load_confirmation(tmp_path)


def test_the_file_is_indented_and_the_missing_file_message_is_exact(
    tmp_path: Path,
) -> None:
    """
    Write a readable file and explain a missing one in plain words.

    :param Path tmp_path: The results folder.
    :returns: None. A pass means two-space indentation and the exact
        message.
    :rtype: None
    """
    save_confirmation(tmp_path, 3, ConfirmVerdict(True, ()), None)
    text = (tmp_path / CONFIRM_FILE).read_text(encoding="utf-8")
    assert text.startswith('{\n  "block": 3,\n  "passed": true')
    with pytest.raises(TuneError) as caught:
        load_confirmation(tmp_path / "other")
    assert str(caught.value) == (
        "no confirmation yet: run `crisol tune confirm` first"
    )
