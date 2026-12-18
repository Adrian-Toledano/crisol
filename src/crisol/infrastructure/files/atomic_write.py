"""Write a text file atomically, and only when its content changed.

Any llama-swap reload unloads the running model (ADR-0024), so an unchanged
config must not be touched: no new inode, no new mtime. The candidate is
first written to a temp file in the target's directory (so the rename stays
on one filesystem), which lets a later step validate it before the replace.

The file is ordered constants, then functions.
"""

import contextlib
import os
import stat
import tempfile
from pathlib import Path

DEFAULT_MODE = 0o644


def write_if_changed(target: Path, text: str) -> bool:
    """
    Replace `target` with `text` atomically unless it is byte-identical.

    :param Path target: The file to write.
    :param str text: The new content (UTF-8).
    :returns: True when the file was written, False when it was unchanged.
    :rtype: bool
    :raises OSError: When the temp write or the replace fails; the old
        file is left intact and the temp file is removed.
    """
    data = text.encode("utf-8")
    if has_content(target, data):
        return False
    temp = write_temp(target, data)
    replace_with(temp, target)
    return True


def has_content(target: Path, data: bytes) -> bool:
    """
    Tell whether `target` exists with exactly `data`.

    :param Path target: The file to compare.
    :param bytes data: The expected bytes.
    :returns: True when the file exists and holds `data`.
    :rtype: bool
    """
    try:
        return target.read_bytes() == data
    except FileNotFoundError:
        return False


def write_temp(target: Path, data: bytes) -> Path:
    """
    Write `data` to a flushed, synced temp file beside `target`.

    The temp file gets the mode of `target`, or `DEFAULT_MODE` when new.

    :param Path target: The file the temp will later replace.
    :param bytes data: The bytes to write.
    :returns: The temp file path.
    :rtype: Path
    :raises OSError: When writing fails; the temp file is removed first.
    """
    handle, name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    temp = Path(name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.chmod(mode_of(target))
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return temp


def mode_of(target: Path) -> int:
    """
    Return the permission bits of `target`, or the default when missing.

    :param Path target: The file to inspect.
    :returns: The permission bits.
    :rtype: int
    """
    try:
        return stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        return DEFAULT_MODE


def replace_with(temp: Path, target: Path) -> None:
    """
    Move `temp` over `target`, removing `temp` if the move fails.

    :param Path temp: The finished temp file.
    :param Path target: The file to replace.
    :returns: None.
    :rtype: None
    :raises OSError: When the replace fails.
    """
    try:
        temp.replace(target)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)
        raise
