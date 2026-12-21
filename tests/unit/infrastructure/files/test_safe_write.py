"""Unit tests for the safe file edit used by `connect --write`.

Every file lives under a pytest temp directory.

The file is ordered constants, functions, then tests.
"""

import os
import re
import shutil
import stat
from pathlib import Path

import pytest

from crisol.infrastructure.files import atomic_write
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


CRLF_TEXT = "a\r\nb\r\n"
ACCENTED = "café ñ €\n"


def test_crlf_text_is_written_and_given_to_edit_as_it_is(
    tmp_path: Path,
) -> None:
    """
    Check line endings are never translated, in either direction.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the edit saw the CRLF text and the file
        holds exactly the CRLF bytes the edit returned.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_bytes(CRLF_TEXT.encode())
    seen: list[str | None] = []

    def keep_crlf(old: str | None) -> str | None:
        seen.append(old)
        return CRLF_TEXT + "c\r\n"

    safe_write(target, keep_crlf, accept, BLANK)
    assert seen == [CRLF_TEXT]
    assert target.read_bytes() == b"a\r\nb\r\nc\r\n"


def test_text_is_written_as_utf_8_bytes(tmp_path: Path) -> None:
    """
    Check non-ASCII text lands as UTF-8 bytes.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the bytes are the UTF-8 encoding.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    safe_write(target, lambda _old: ACCENTED, accept, BLANK)
    assert target.read_bytes() == ACCENTED.encode("utf-8")


def test_the_text_is_written_as_utf_8_bytes_untranslated(
    tmp_path: Path,
) -> None:
    """
    Check the bytes on disk are the UTF-8 text, newlines untouched, so a
    different locale or platform cannot change them.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the file holds the exact UTF-8 bytes of
        a text with a CRLF and a non-ASCII letter.
    :rtype: None
    """
    text = "caf\u00e9\r\nline\n"
    target = tmp_path / "f.txt"
    safe_write(target, lambda _old: text, accept, BLANK)
    assert target.read_bytes() == text.encode("utf-8")


def test_the_temp_file_is_hidden_beside_the_target_and_gone_after(
    tmp_path: Path,
) -> None:
    """
    Check the temp file's place and name while the check runs.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means a `.f.txt.*.tmp` file sat in the target
        directory during the check and no such file is left.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    during: list[list[str]] = []

    def look(_written: str, _old: str) -> None:
        during.append(entries(tmp_path))

    safe_write(target, to_new, look, BLANK)
    temps = [n for n in during[0] if n != "f.txt"]
    assert len(temps) == 1
    assert temps[0].startswith(".f.txt.")
    assert temps[0].endswith(".tmp")
    assert not [n for n in entries(tmp_path) if n.endswith(".tmp")]


def test_a_backup_name_ends_with_a_date_and_time_stamp(
    tmp_path: Path,
) -> None:
    """
    Check the real stamp has the shape `YYYYMMDD-HHMMSS`.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the backup name matches the shape and
        the stamp function alone gives 15 characters.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    outcome = safe_write(target, to_new, accept, BLANK)
    assert outcome[1] is not None
    assert re.fullmatch(r"f\.txt\.bak-\d{8}-\d{6}", outcome[1].name)
    assert re.fullmatch(r"\d{8}-\d{6}", module.backup_stamp())


def test_a_reserved_backup_is_private_whatever_the_umask(
    tmp_path: Path,
) -> None:
    """
    Check the empty backup is created with mode 600, not the default.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the new file has mode 0o600 even
        with an empty umask.
    :rtype: None
    """
    previous = os.umask(0)
    try:
        backup = module.reserve_backup(tmp_path / "f.txt")
    finally:
        os.umask(previous)
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600


def test_a_vanished_temp_file_does_not_hide_the_real_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check cleanup of a temp file that is already gone is silent.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the original `OSError` surfaces.
    :rtype: None
    """

    def vanish_and_fail(real: Path) -> int:
        for leftover in real.parent.glob(".*.tmp"):
            leftover.unlink()
        raise OSError("chmod failed")

    monkeypatch.setattr(atomic_write, "mode_of", vanish_and_fail)
    with pytest.raises(OSError, match=r"^chmod failed$"):
        safe_write(tmp_path / "f.txt", to_new, accept, BLANK)


def test_a_vanished_backup_does_not_hide_the_real_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check cleanup of a backup that is already gone is silent.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the original `OSError` surfaces.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def vanish_and_fail(_real: Path, _snapshot: module.Snapshot) -> None:
        for backup in tmp_path.glob("f.txt.bak-*"):
            backup.unlink()
        raise OSError("swap refused")

    monkeypatch.setattr(module, "ensure_unchanged", vanish_and_fail)
    with pytest.raises(OSError, match=r"^swap refused$"):
        safe_write(target, to_new, accept, BLANK)


def test_a_vanished_empty_backup_does_not_hide_a_failed_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a failed copy removes its empty backup, even if already gone.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the original `OSError` surfaces.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def vanish_and_fail(_source: Path, destination: Path) -> None:
        destination.unlink()
        raise OSError("copy refused")

    monkeypatch.setattr(shutil, "copy2", vanish_and_fail)
    with pytest.raises(OSError, match=r"^copy refused$"):
        safe_write(target, to_new, accept, BLANK)


def test_the_error_texts_are_the_ones_the_cli_prints(
    tmp_path: Path,
) -> None:
    """
    Check the exact messages of the link and race errors.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means each message is exactly as documented.
    :rtype: None
    """
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    (tmp_path / "one").symlink_to(tmp_path / "two")
    (tmp_path / "two").symlink_to(tmp_path / "one")
    loop = tmp_path / "one" / "f.txt"
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def editor_saves(_written: str, _old: str) -> None:
        target.write_text("the editor saved this\n")

    expected = (
        (dangling, accept, "is a symlink to a missing file"),
        (loop, accept, "is a symlink loop"),
        (target, editor_saves, "changed while writing; run again"),
    )
    for path, check, message in expected:
        with pytest.raises(OSError, match=r".") as raised:
            safe_write(path, to_new, check, BLANK)
        assert str(raised.value) == message


def test_the_check_gets_the_text_read_back_from_the_temp_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the check sees what is on disk, not the text handed in.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means that when the temp file holds other
        bytes than asked, the check receives those bytes.
    :rtype: None
    """
    original = atomic_write.write_temp

    def write_other(real: Path, _data: bytes) -> Path:
        return original(real, b"on disk\n")

    monkeypatch.setattr(atomic_write, "write_temp", write_other)
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    seen: list[str] = []

    def record(written: str, _old: str) -> None:
        seen.append(written)

    safe_write(target, to_new, record, BLANK)
    assert seen == ["on disk\n"]


def test_a_failed_copy_leaves_no_empty_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check the reserved empty backup is removed when the copy fails.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the empty backup existed when the
        copy failed and no `f.txt.bak-*` is left afterwards.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    present: list[bool] = []

    def refuse(_source: Path, destination: Path) -> None:
        present.append(destination.exists())
        raise OSError("copy refused")

    monkeypatch.setattr(shutil, "copy2", refuse)
    with pytest.raises(OSError, match=r"^copy refused$"):
        safe_write(target, to_new, accept, BLANK)
    assert present == [True]
    assert list(tmp_path.glob("f.txt.bak-*")) == []
    assert entries(tmp_path) == ["f.txt"]


def test_a_file_deleted_during_the_check_is_reported_as_changed(
    tmp_path: Path,
) -> None:
    """
    Check a target deleted before the backup gets the changed refusal.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError "changed while writing" (not
        FileNotFoundError), no target, no temp file and no backup.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def deleted(_written: str, _old: str) -> None:
        target.unlink()

    with pytest.raises(OSError, match="changed while writing") as caught:
        safe_write(target, to_new, deleted, BLANK)
    assert not isinstance(caught.value, FileNotFoundError)
    assert entries(tmp_path) == []


def test_a_file_deleted_after_the_backup_aborts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check a target that vanishes before the swap is not recreated.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError "changed while writing", no
        target, no temp file and no backup.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    original = module.back_up

    def back_up_then_delete(
        real: Path, snapshot: module.Snapshot
    ) -> Path | None:
        backup = original(real, snapshot)
        real.unlink()
        return backup

    monkeypatch.setattr(module, "back_up", back_up_then_delete)
    with pytest.raises(OSError, match="changed while writing"):
        safe_write(target, to_new, accept, BLANK)
    assert entries(tmp_path) == []


def test_an_edit_with_the_same_size_but_another_mtime_aborts(
    tmp_path: Path,
) -> None:
    """
    Check the mtime alone is enough to see the file changed.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError and the editor's bytes kept.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    before = target.stat().st_mtime_ns

    def same_size_later(_written: str, _old: str) -> None:
        target.write_text("OLD\n")
        os.utime(target, ns=(before + 10**9, before + 10**9))

    with pytest.raises(OSError, match="changed while writing"):
        safe_write(target, to_new, same_size_later, BLANK)
    assert target.read_text() == "OLD\n"
    assert entries(tmp_path) == ["f.txt"]


def test_an_edit_with_the_same_mtime_but_another_size_aborts(
    tmp_path: Path,
) -> None:
    """
    Check the size alone is enough to see the file changed.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means OSError and the editor's bytes kept.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)
    before = target.stat().st_mtime_ns

    def longer_same_time(_written: str, _old: str) -> None:
        target.write_text("old and longer\n")
        os.utime(target, ns=(before, before))

    with pytest.raises(OSError, match="changed while writing"):
        safe_write(target, to_new, longer_same_time, BLANK)
    assert target.read_text() == "old and longer\n"
    assert entries(tmp_path) == ["f.txt"]


def test_an_interrupt_in_the_check_removes_the_temp_file(
    tmp_path: Path,
) -> None:
    """
    Check Ctrl-C during the check leaves the directory as it was.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means KeyboardInterrupt comes through, the
        old bytes stay and only the file is in the directory.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def interrupt(_written: str, _old: str) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        safe_write(target, to_new, interrupt, BLANK)
    assert target.read_text() == OLD
    assert entries(tmp_path) == ["f.txt"]


def test_an_interrupt_after_the_backup_removes_it_and_the_temp_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Check Ctrl-C between the backup and the swap cleans both up.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means KeyboardInterrupt comes through, the
        old bytes stay, and no backup or temp file is left.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text(OLD)

    def interrupt(_real: Path, _snapshot: module.Snapshot) -> None:
        assert list(tmp_path.glob("f.txt.bak-*"))
        raise KeyboardInterrupt

    monkeypatch.setattr(module, "ensure_unchanged", interrupt)
    with pytest.raises(KeyboardInterrupt):
        safe_write(target, to_new, accept, BLANK)
    assert target.read_text() == OLD
    assert entries(tmp_path) == ["f.txt"]


def test_a_file_gone_before_the_copy_keeps_its_cause(
    tmp_path: Path,
) -> None:
    """
    Check the "changed while writing" error chains the original error.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing; a pass means the cause is a `FileNotFoundError`
        and the empty backup is removed.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    snapshot = module.Snapshot(OLD, None)
    with pytest.raises(OSError, match="changed while writing") as caught:
        module.back_up(target, snapshot)
    assert isinstance(caught.value.__cause__, FileNotFoundError)
    assert entries(tmp_path) == []
