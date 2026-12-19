"""The safe write of `crisol connect copilot --write`.

The only I/O of the Copilot merge. The steps: back the file up, write the
new text to a temp file in the same directory, check that file, then swap
it in with one atomic `os.replace`. On any failure the temp file is deleted
and the original is left as it was.

The file is ordered constants, then functions.
"""

import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from crisol.application.copilot_merge import (
    CopilotMerge,
    InvalidCopilotConfig,
    merge_copilot_config,
    validate_copilot_write,
)
from crisol.entrypoints.cli.common import exit_with_error

EMPTY_ARRAY = "[]"

BackupPicker = Callable[[Path], Path]


def write_copilot_config(
    target: Path, rendered: str, replace: bool, pick_backup: BackupPicker
) -> str:
    """
    Create the file or merge into it, safely, or exit 1.

    :param Path target: The chatLanguageModels.json file.
    :param str rendered: The rendered group text.
    :param bool replace: Whether same-id models are replaced.
    :param BackupPicker pick_backup: Gives a backup path that is free.
    :returns: The summary to print.
    :rtype: str
    :raises typer.Exit: With code 1 if the existing file cannot be merged,
        the check of the new file fails or a file operation fails; the
        original is unchanged then.
    """
    try:
        original = read_original(target)
        base = EMPTY_ARRAY if original is None else original
        merge = merge_copilot_config(base, rendered, replace)
        if original is not None and not merge.changed:
            return summary(target, merge, False, None)
        backup = back_up(target, original is not None, pick_backup)
        swap_in(target, merge.text, base, rendered)
        return summary(target, merge, True, backup)
    except (InvalidCopilotConfig, OSError) as error:
        exit_with_error(f"{target}: {error}; the file was not changed")


def read_original(target: Path) -> str | None:
    """
    Read the existing file.

    :param Path target: The file.
    :returns: Its text, or None when it does not exist.
    :rtype: str | None
    """
    if not target.exists():
        return None
    return target.read_text(encoding="utf-8")


def back_up(
    target: Path, exists: bool, pick_backup: BackupPicker
) -> Path | None:
    """
    Copy the existing file to a new backup name.

    :param Path target: The file.
    :param bool exists: Whether there is a file to copy.
    :param BackupPicker pick_backup: Gives a free backup path.
    :returns: The backup path, or None when there was no file.
    :rtype: Path | None
    """
    if not exists:
        return None
    backup = pick_backup(target)
    shutil.copy2(target, backup)
    return backup


def swap_in(target: Path, text: str, original: str, rendered: str) -> None:
    """
    Write a temp file, check it and replace the target with it.

    :param Path target: The file to replace.
    :param str text: The new text.
    :param str original: The text before the merge, for the check.
    :param str rendered: The rendered group, for the check.
    :returns: Nothing; the temp file is gone afterwards, success or not.
    :rtype: None
    :raises InvalidCopilotConfig: If the written file fails the check.
    :raises OSError: If a file operation fails.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = write_temp(target, text)
    try:
        validate_copilot_write(
            temp.read_text(encoding="utf-8"), original, rendered
        )
        Path(temp).replace(target)
    finally:
        temp.unlink(missing_ok=True)


def write_temp(target: Path, text: str) -> Path:
    """
    Write the text to a new temp file next to the target.

    :param Path target: The file the temp file will replace.
    :param str text: The text.
    :returns: The temp file, with the target's permissions when it exists.
    :rtype: Path
    :raises OSError: If the file cannot be written; it is deleted then.
    """
    descriptor, name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        if target.exists():
            shutil.copymode(target, temp)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return temp


def summary(
    target: Path, merge: CopilotMerge, wrote: bool, backup: Path | None
) -> str:
    """
    Describe what a write did.

    :param Path target: The file.
    :param CopilotMerge merge: The names added, skipped and replaced.
    :param bool wrote: Whether the file was written.
    :param Path | None backup: The backup made, if any.
    :returns: Lines ending in a newline.
    :rtype: str
    """
    verb = "wrote" if wrote else "unchanged"
    lines = [f"{verb} {target}"]
    labelled = (
        ("added", merge.added),
        ("skipped (id exists; --yes replaces)", merge.skipped),
        ("replaced", merge.replaced),
    )
    for label, names in labelled:
        if names:
            lines.append(f"{label}: " + ", ".join(names))
    if merge.dropped and wrote:
        lines.append(f"dropped placeholder models: {merge.dropped}")
    if backup is not None:
        lines.append(f"backup: {backup}")
    return "\n".join(lines) + "\n"
