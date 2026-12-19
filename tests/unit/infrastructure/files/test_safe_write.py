"""Unit tests for the safe file edit used by `connect --write`.

Every file lives under a pytest temp directory.

The file is ordered constants, functions, then tests.
"""

import os
import stat
from pathlib import Path

import pytest

from crisol.infrastructure.files import safe_write as module
from crisol.infrastructure.files.safe_write import safe_write

OLD = "old\n"
NEW = "new\n"
STAMP = "20260101-000000"
BLANK = "[]"


def accept(_written: str, _old: str) -> None:
    """
    Pass every text.

    :param str _written: Ignored.
    :param str _old: Ignored.
    :returns: Nothing.
    :rtype: None
    """


def to_new(_old: str | None) -> str | None:
    """
    Always answer the new text.

    :param str | None _old: Ignored.
    :returns: The new text.
    :rtype: str | None
    """
    return NEW


def entries(directory: Path) -> list[str]:
    """
    List the names in a directory.

    :param Path directory: The directory.
    :returns: The names, sorted.
    :rtype: list[str]
    """
    return sorted(p.name for p in directory.iterdir())


def test_creates_a_new_file_with_its_parent(tmp_path: Path) -> None:
    """
    Check a missing file is created and no backup is made.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means written, no backup, only the file.
    :rtype: None
    """
    target = tmp_path / "sub" / "f.txt"
    outcome = safe_write(target, to_new, accept, BLANK)
    assert outcome == (True, None)
    assert target.read_text() == NEW
    assert entries(target.parent) == ["f.txt"]
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


def test_replaces_and_backs_up_byte_for_byte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the old bytes go to a backup and the file gets the new text.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the backup path is returned and holds
        the old bytes, and the file mode is kept.
    :rtype: None
    """
    monkeypatch.setattr(module, "backup_stamp", lambda: STAMP)
    target = tmp_path / "f.txt"
    target.write_bytes(b"old\r\n\xc3\xa9")
    target.chmod(0o600)
    outcome = safe_write(target, to_new, accept, BLANK)
    backup = tmp_path / f"f.txt.bak-{STAMP}"
    assert outcome == (True, backup)
    assert backup.read_bytes() == b"old\r\n\xc3\xa9"
    assert target.read_text() == NEW
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert entries(tmp_path) == sorted([backup.name, "f.txt"])


def test_a_backup_never_overwrites_an_older_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check taken backup names get a number.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means older backups keep their content.
    :rtype: None
    """
    monkeypatch.setattr(module, "backup_stamp", lambda: STAMP)
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    first = tmp_path / f"f.txt.bak-{STAMP}"
    first.write_text("one")
    (tmp_path / f"f.txt.bak-{STAMP}-1").write_text("two")
    outcome = safe_write(target, to_new, accept, BLANK)
    assert outcome == (True, tmp_path / f"f.txt.bak-{STAMP}-2")
    assert first.read_text() == "one"
    assert (tmp_path / f"f.txt.bak-{STAMP}-1").read_text() == "two"


def test_nothing_to_change_touches_nothing(tmp_path: Path) -> None:
    """
    Check `edit` answering None leaves the file, mtime and directory alone.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means (False, None) and no new file.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    before = target.stat().st_mtime_ns
    outcome = safe_write(target, lambda _old: None, accept, BLANK)
    assert outcome == (False, None)
    assert target.stat().st_mtime_ns == before
    assert entries(tmp_path) == ["f.txt"]


def test_edit_gets_none_for_missing_and_text_for_existing(
    tmp_path: Path,
) -> None:
    """
    Check what `edit` and `check` are given.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means None then the old text, and the check
        sees the written text with the old one (the blank when missing or
        whitespace-only).
    :rtype: None
    """
    target = tmp_path / "f.txt"
    seen: list[object] = []

    def spy_edit(old: str | None) -> str | None:
        seen.append(old)
        return NEW

    def spy_check(written: str, old: str) -> None:
        seen.append((written, old))

    safe_write(target, spy_edit, spy_check, BLANK)
    safe_write(target, spy_edit, spy_check, BLANK)
    target.write_text("  \n\t")
    safe_write(target, spy_edit, spy_check, BLANK)
    assert seen == [
        None,
        (NEW, BLANK),
        NEW,
        (NEW, NEW),
        "  \n\t",
        (NEW, BLANK),
    ]


def test_a_failing_check_keeps_the_original(tmp_path: Path) -> None:
    """
    Check a rejected temp file is removed, with no backup and no swap.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the error comes through, the bytes are
        the old ones and only the file is in the directory.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def reject(_written: str, _old: str) -> None:
        raise ValueError("forced")

    with pytest.raises(ValueError, match="forced"):
        safe_write(target, to_new, reject, BLANK)
    assert target.read_text() == OLD
    assert entries(tmp_path) == ["f.txt"]


def test_the_check_reads_the_temp_file_back(tmp_path: Path) -> None:
    """
    Check the check sees what is on disk in the same directory.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means a temp file exists beside the target
        during the check and holds the new text.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    found: list[str] = []

    def look(_written: str, _old: str) -> None:
        temps = [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]
        found.extend(p.read_text() for p in temps)

    safe_write(target, to_new, look, BLANK)
    assert found == [NEW]


def test_a_failing_replace_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an error in the swap keeps the file; no temp file, no backup.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError, the old bytes, only the file.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def boom(_src: object, _dst: object) -> None:
        raise OSError("disk says no")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk says no"):
        safe_write(target, to_new, accept, BLANK)
    assert target.read_text() == OLD
    assert entries(tmp_path) == ["f.txt"]


def test_a_failing_replace_of_a_new_file_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a failed swap for a new file leaves an empty directory.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError and nothing in the directory.
    :rtype: None
    """

    def boom(_src: object, _dst: object) -> None:
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="nope"):
        safe_write(tmp_path / "f.txt", to_new, accept, BLANK)
    assert entries(tmp_path) == []


def test_a_partial_write_leaves_the_original(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check an error while writing the temp file removes it.

    :param Path tmp_path: A scratch directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing; a pass means OSError, the old bytes, only the file.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def boom(_descriptor: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError, match="disk full"):
        safe_write(target, to_new, accept, BLANK)
    assert target.read_text() == OLD
    assert entries(tmp_path) == ["f.txt"]


def test_a_change_between_read_and_swap_aborts(tmp_path: Path) -> None:
    """
    Check an editor writing the file meanwhile wins: nothing is replaced.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError "changed while writing", the
        editor's text kept, no temp file and no backup.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def editor_saves(_written: str, _old: str) -> None:
        target.write_text("the editor saved this\n")

    with pytest.raises(OSError, match="changed while writing"):
        safe_write(target, to_new, editor_saves, BLANK)
    assert target.read_text() == "the editor saved this\n"
    assert entries(tmp_path) == ["f.txt"]


def test_a_file_that_appears_meanwhile_aborts(tmp_path: Path) -> None:
    """
    Check a file created after a missing read is not overwritten.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError and the other text kept.
    :rtype: None
    """
    target = tmp_path / "f.txt"

    def appears(_written: str, _old: str) -> None:
        target.write_text("someone else\n")

    with pytest.raises(OSError, match="changed while writing"):
        safe_write(target, to_new, appears, BLANK)
    assert target.read_text() == "someone else\n"
    assert entries(tmp_path) == ["f.txt"]


def test_a_symlink_stays_a_link_and_the_real_file_changes(
    tmp_path: Path,
) -> None:
    """
    Check the file behind a link is updated, in its own directory.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the link still points there, the real
        file has the new text and the backup is beside the real file.
    :rtype: None
    """
    real_dir = tmp_path / "dotfiles"
    real_dir.mkdir()
    real = real_dir / "real.txt"
    real.write_text(OLD)
    link = tmp_path / "link.txt"
    link.symlink_to(real)
    outcome = safe_write(link, to_new, accept, BLANK)
    assert link.is_symlink()
    assert link.resolve() == real.resolve()
    assert real.read_text() == NEW
    assert outcome[1] is not None
    assert outcome[1].parent == real_dir.resolve()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "dotfiles",
        "link.txt",
    ]


def test_a_dangling_symlink_is_an_error(tmp_path: Path) -> None:
    """
    Check a link to a missing file is refused and nothing is created.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError, the link kept, no new file.
    :rtype: None
    """
    link = tmp_path / "link.txt"
    link.symlink_to(tmp_path / "missing.txt")
    with pytest.raises(OSError, match="symlink"):
        safe_write(link, to_new, accept, BLANK)
    assert link.is_symlink()
    assert entries(tmp_path) == ["link.txt"]


def test_a_symlink_loop_is_an_error(tmp_path: Path) -> None:
    """
    Check a link that points to itself is refused.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError.
    :rtype: None
    """
    link = tmp_path / "loop.txt"
    link.symlink_to(link)
    with pytest.raises(OSError, match="symlink"):
        safe_write(link, to_new, accept, BLANK)


def test_a_non_utf8_file_is_refused_untouched(tmp_path: Path) -> None:
    """
    Check undecodable bytes raise before anything is made.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means UnicodeDecodeError, the same bytes and
        only the file in the directory.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(UnicodeDecodeError):
        safe_write(target, to_new, accept, BLANK)
    assert target.read_bytes() == b"\xff\xfe\x00bad"
    assert entries(tmp_path) == ["f.txt"]
