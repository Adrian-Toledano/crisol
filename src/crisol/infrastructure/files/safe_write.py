"""Edit a user's text file safely: back up, check, swap, never half-write.

The steps: read the file; make the new text; write it to a temp file in the
real file's directory and fsync it; read the temp file back and run the
caller's check; copy the original to a backup that never overwrites an older
one; make sure the original did not change meanwhile; swap with one atomic
`os.replace`. On any failure the temp file (and a backup made in this run)
is removed and the original is left as it was. A symlink is followed: the
file it points to is the one replaced, and the link stays a link.

The file is ordered constants, classes, then functions.
"""

import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

NEW_FILE_MODE = 0o644
BACKUP_MODE = 0o600

Edit = Callable[[str | None], str | None]
Check = Callable[[str, str], None]
Signature = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Snapshot:
    """
    What was read of the file.

    :ivar str | None text: The decoded text; None when it did not exist.
    :ivar Signature | None signature: Its mtime in ns and its size; None
        when it did not exist.
    """

    text: str | None
    signature: Signature | None


def safe_write(
    target: Path, edit: Edit, check: Check, blank: str
) -> tuple[bool, Path | None]:
    """
    Change the file with `edit`, safely.

    :param Path target: The file; a symlink is followed.
    :param Edit edit: Gets the old text (None when the file is missing) and
        returns the new text, or None for "nothing to change".
    :param Check check: Gets the text read back from the temp file and the
        old text (`blank` when missing or blank); raises when it is wrong.
    :param str blank: The old text given to `check` for a missing or
        whitespace-only file.
    :returns: Whether the file was written, and the backup made (None for
        a new file or when nothing was written).
    :rtype: tuple[bool, Path | None]
    :raises UnicodeDecodeError: If the file is not UTF-8.
    :raises OSError: If a file operation fails, the link is broken or the
        file changed while writing.
    """
    real = resolve(target)
    snapshot = read_snapshot(real)
    new_text = edit(snapshot.text)
    if new_text is None:
        return False, None
    real.parent.mkdir(parents=True, exist_ok=True)
    old_text = effective_old(snapshot, blank)
    return True, replace_checked(real, new_text, snapshot, old_text, check)


def resolve(target: Path) -> Path:
    """
    Find the real file behind a path.

    :param Path target: The path, maybe a symlink.
    :returns: The resolved path.
    :rtype: Path
    :raises OSError: If the path is a dangling symlink or a loop.
    """
    if target.is_symlink() and not target.exists():
        raise OSError("is a symlink to a missing file")
    try:
        return target.resolve()
    except RuntimeError as error:
        raise OSError("is a symlink loop") from error


def read_snapshot(real: Path) -> Snapshot:
    """
    Read the file and note its mtime and size.

    :param Path real: The resolved file.
    :returns: The snapshot; empty when the file does not exist.
    :rtype: Snapshot
    :raises UnicodeDecodeError: If the file is not UTF-8.
    :raises OSError: If it cannot be read.
    """
    try:
        data = real.read_bytes()
        signature = signature_of(real)
    except FileNotFoundError:
        return Snapshot(None, None)
    return Snapshot(data.decode("utf-8"), signature)


def signature_of(real: Path) -> Signature:
    """
    Take the mtime in ns and the size of a file.

    :param Path real: The file.
    :returns: The pair.
    :rtype: Signature
    :raises FileNotFoundError: If it does not exist.
    """
    status = real.stat()
    return status.st_mtime_ns, status.st_size


def effective_old(snapshot: Snapshot, blank: str) -> str:
    """
    Give the old text for the check.

    :param Snapshot snapshot: What was read.
    :param str blank: The text standing for a missing or blank file.
    :returns: The text, or `blank`.
    :rtype: str
    """
    if snapshot.text is None or not snapshot.text.strip():
        return blank
    return snapshot.text


def replace_checked(
    real: Path, text: str, snapshot: Snapshot, old_text: str, check: Check
) -> Path | None:
    """
    Write the temp file, check it, back up and swap.

    :param Path real: The file to replace.
    :param str text: The new text.
    :param Snapshot snapshot: What was read before.
    :param str old_text: The old text for the check.
    :param Check check: The caller's check.
    :returns: The backup path, or None when the file was new.
    :rtype: Path | None
    :raises OSError: On a failed operation or a change in between.
    """
    temp = write_temp(real, text)
    backup: Path | None = None
    try:
        check(temp.read_text(encoding="utf-8"), old_text)
        backup = back_up(real, snapshot)
        ensure_unchanged(real, snapshot)
        Path(temp).replace(real)
    except BaseException:
        if backup is not None:
            backup.unlink(missing_ok=True)
        raise
    finally:
        temp.unlink(missing_ok=True)
    return backup


def write_temp(real: Path, text: str) -> Path:
    """
    Write the text to a synced temp file beside the real file.

    :param Path real: The file the temp will replace.
    :param str text: The text.
    :returns: The temp file, with the file's mode (or `NEW_FILE_MODE`).
    :rtype: Path
    :raises OSError: If writing fails; the temp is removed first.
    """
    descriptor, name = tempfile.mkstemp(
        dir=real.parent, prefix=f".{real.name}.", suffix=".tmp"
    )
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        temp.chmod(mode_of(real))
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return temp


def mode_of(real: Path) -> int:
    """
    Read the permission bits of a file.

    :param Path real: The file.
    :returns: The bits, or `NEW_FILE_MODE` when it is missing.
    :rtype: int
    """
    try:
        return stat.S_IMODE(real.stat().st_mode)
    except FileNotFoundError:
        return NEW_FILE_MODE


def back_up(real: Path, snapshot: Snapshot) -> Path | None:
    """
    Copy the file to a new backup name.

    :param Path real: The file.
    :param Snapshot snapshot: What was read; None text means no file.
    :returns: The backup path, or None when there is no file.
    :rtype: Path | None
    :raises OSError: If the copy fails; the empty backup is removed.
    """
    if snapshot.text is None:
        return None
    backup = reserve_backup(real)
    try:
        shutil.copy2(real, backup)
    except BaseException:
        backup.unlink(missing_ok=True)
        raise
    return backup


def reserve_backup(real: Path) -> Path:
    """
    Create an empty backup file under a name nobody has used.

    :param Path real: The file being backed up.
    :returns: The new path: `<name>.bak-<time>`, with `-1`, `-2`... when
        taken. The name is claimed with O_EXCL, so two runs never share it.
    :rtype: Path
    :raises OSError: If a file cannot be created.
    """
    base = f"{real.name}.bak-{backup_stamp()}"
    number = 0
    while True:
        suffix = f"-{number}" if number else ""
        candidate = real.with_name(base + suffix)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        try:
            os.close(os.open(candidate, flags, BACKUP_MODE))
        except FileExistsError:
            number += 1
        else:
            return candidate


def backup_stamp() -> str:
    """
    Name the current time for a backup file.

    :returns: The local time as `YYYYMMDD-HHMMSS`.
    :rtype: str
    """
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def ensure_unchanged(real: Path, snapshot: Snapshot) -> None:
    """
    Refuse to swap when the file moved on since it was read.

    :param Path real: The file.
    :param Snapshot snapshot: What was read.
    :returns: Nothing; a pass means mtime and size are as at read time (or
        the file is still missing).
    :rtype: None
    :raises OSError: If they differ.
    """
    try:
        now: Signature | None = signature_of(real)
    except FileNotFoundError:
        now = None
    if now != snapshot.signature:
        raise OSError("changed while writing; run again")
