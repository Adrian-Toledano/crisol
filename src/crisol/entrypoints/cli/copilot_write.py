"""The merge of `crisol connect copilot --write`.

The text work is `application.copilot_merge`; the file work is the shared
safe write (backup, checked temp file, atomic swap). A file with comments
is refused, because the merge is strict JSON.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from pathlib import Path

from crisol.application.copilot_merge import (
    CopilotMerge,
    merge_copilot_config,
    validate_copilot_write,
)
from crisol.entrypoints.cli.safe_edit import Labelled, edit_file, summary

EMPTY_ARRAY = "[]"


@dataclass(slots=True)
class CopilotEdit:
    """
    The edit of one run, which keeps what the merge touched.

    :ivar str rendered: The rendered group text.
    :ivar bool replace: Whether same-id models are replaced.
    :ivar CopilotMerge | None merge: The last merge, once made.
    """

    rendered: str
    replace: bool
    merge: CopilotMerge | None = None

    def __call__(self, old: str | None) -> str | None:
        """
        Make the new file text.

        :param str | None old: The file text; None when missing.
        :returns: The text to write; None when nothing would change.
        :rtype: str | None
        """
        blank = old is None or not old.strip()
        base = EMPTY_ARRAY if blank or old is None else old
        self.merge = merge_copilot_config(base, self.rendered, self.replace)
        return self.merge.text if self.merge.changed else None


def write_copilot_config(target: Path, rendered: str, replace: bool) -> str:
    """
    Create the file or merge into it, safely, or exit 1.

    :param Path target: The chatLanguageModels.json file.
    :param str rendered: The rendered group text.
    :param bool replace: Whether same-id models are replaced.
    :returns: The summary to print.
    :rtype: str
    :raises typer.Exit: With code 1 if the existing file cannot be merged,
        the check of the new file fails or a file operation fails; the
        original is unchanged then.
    """
    edit = CopilotEdit(rendered, replace)

    def check(written: str, old: str) -> None:
        validate_copilot_write(written, old, rendered)

    written = edit_file(target, edit, check, EMPTY_ARRAY)
    return summary(target, written, labelled(edit.merge), notes(edit.merge))


def labelled(merge: CopilotMerge | None) -> Labelled:
    """
    Pair each outcome label with its names.

    :param CopilotMerge | None merge: The merge of the run.
    :returns: The pairs for `summary`; empty without a merge. Replaced
        names are listed only when the file changed.
    :rtype: Labelled
    """
    if merge is None:
        return ()
    done = merge.changed
    return (
        ("added", merge.added),
        ("skipped (id exists; --yes replaces)", merge.skipped),
        ("replaced", merge.replaced if done else ()),
    )


def notes(merge: CopilotMerge | None) -> tuple[str, ...]:
    """
    Word the extra lines of a written file.

    :param CopilotMerge | None merge: The merge of the run.
    :returns: The dropped-placeholder line, or nothing.
    :rtype: tuple[str, ...]
    """
    if merge is None or not merge.dropped:
        return ()
    return (f"dropped placeholder models: {merge.dropped}",)
