"""What both `connect --write` commands share around the safe write.

The routine comes from `bootstrap`; this module runs it, turns its errors
into one clean exit, and words the summary.

The file is ordered constants, then functions.
"""

from pathlib import Path

from crisol.application.continue_merge import InvalidContinueConfig
from crisol.application.copilot_merge import InvalidCopilotConfig
from crisol.application.safe_write import Check, Edit, Written
from crisol.bootstrap import build_safe_writer
from crisol.entrypoints.cli.common import exit_with_error

UNCHANGED = "the file was not changed"

Labelled = tuple[tuple[str, tuple[str, ...]], ...]


def edit_file(target: Path, edit: Edit, check: Check, blank: str) -> Written:
    """
    Run the safe write, or exit 1 with the file unchanged.

    :param Path target: The file.
    :param Edit edit: Old text to new text, or None for no change.
    :param Check check: Checks the temp file's text.
    :param str blank: The old text for a missing or blank file.
    :returns: Whether the file was written, and the backup made.
    :rtype: Written
    :raises typer.Exit: With code 1 on a text that is not UTF-8, a merge
        or check that refuses, or a file operation that fails.
    """
    try:
        return build_safe_writer()(target, edit, check, blank)
    except UnicodeDecodeError:
        exit_with_error(f"{target}: not valid UTF-8; {UNCHANGED}")
    except (InvalidContinueConfig, InvalidCopilotConfig, OSError) as error:
        exit_with_error(f"{target}: {error}; {UNCHANGED}")


def summary(
    target: Path,
    written: Written,
    labelled: Labelled,
    notes: tuple[str, ...] = (),
) -> str:
    """
    Describe what a write did.

    :param Path target: The file.
    :param Written written: Whether it was written, and the backup.
    :param Labelled labelled: Pairs of a label and the names it lists;
        empty lists are left out.
    :param tuple[str, ...] notes: Extra lines for a written file.
    :returns: Lines ending in a newline.
    :rtype: str
    """
    wrote, backup = written
    lines = [f"{'wrote' if wrote else 'unchanged'} {target}"]
    for label, names in labelled:
        if names:
            lines.append(f"{label}: " + ", ".join(names))
    if wrote:
        lines.extend(notes)
    if backup is not None:
        lines.append(f"backup: {backup}")
    return "\n".join(lines) + "\n"
