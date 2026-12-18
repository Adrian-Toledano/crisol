"""Unit tests for the atomic, change-only file write (ADR-0024).

The file is ordered constants, then tests.
"""

import os
import stat
from pathlib import Path

import pytest

from crisol.infrastructure.files.atomic_write import write_if_changed

OLD = "old: 1\n"
NEW = "new: 2\n"


def test_writes_a_new_file(tmp_path: Path) -> None:
    """
    A missing target is created and reported as changed.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the file holds the text and True came back.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    assert write_if_changed(target, NEW) is True
    assert target.read_text() == NEW


def test_identical_content_touches_nothing(tmp_path: Path) -> None:
    """
    Identical bytes return False and keep the inode and mtime.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means inode and mtime are unchanged.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    target.write_text(OLD)
    before = target.stat()
    assert write_if_changed(target, OLD) is False
    after = target.stat()
    assert (after.st_ino, after.st_mtime_ns) == (
        before.st_ino,
        before.st_mtime_ns,
    )


def test_changed_content_replaces_the_file(tmp_path: Path) -> None:
    """
    Different text returns True and replaces the content.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the new text is on disk.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    target.write_text(OLD)
    assert write_if_changed(target, NEW) is True
    assert target.read_text() == NEW


def test_keeps_the_file_mode(tmp_path: Path) -> None:
    """
    The replaced file keeps the mode of the old one.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the mode is unchanged.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    target.write_text(OLD)
    target.chmod(0o640)
    write_if_changed(target, NEW)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_failed_replace_keeps_old_file_and_leaves_no_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A failure at the replace step leaves the old file and no temp file.

    :param Path tmp_path: Temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Patches `os.replace`.
    :returns: None; a pass means old text, one entry, error propagated.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    target.write_text(OLD)

    def boom(*_args: object) -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk gone"):
        write_if_changed(target, NEW)
    assert target.read_text() == OLD
    assert list(tmp_path.iterdir()) == [target]


def test_directory_holds_only_the_target_after_a_write(
    tmp_path: Path,
) -> None:
    """
    A successful write leaves no temp file beside the target.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the directory holds only the target.
    :rtype: None
    """
    target = tmp_path / "llama-swap.yaml"
    write_if_changed(target, NEW)
    assert list(tmp_path.iterdir()) == [target]
