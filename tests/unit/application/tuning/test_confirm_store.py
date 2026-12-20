"""Tests for the saved confirmation that `tune apply` reads back.

The file is ordered constants, then tests.
"""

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
