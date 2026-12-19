"""The merge of `crisol connect continue --write`.

The text work is `application.continue_merge`; the file work is the shared
safe write (backup, checked temp file, atomic swap).

The file is ordered classes, then functions.
"""

from dataclasses import dataclass
from pathlib import Path

from crisol.application.continue_merge import (
    ContinueMerge,
    merge_continue_config,
    rendered_names,
    validate_continue_write,
)
from crisol.entrypoints.cli.safe_edit import Labelled, edit_file, summary

BLANK = ""


@dataclass(slots=True)
class ContinueEdit:
    """
    The edit of one run, which keeps what the merge touched.

    :ivar str rendered: The rendered document.
    :ivar bool replace: Whether same-name models are replaced.
    :ivar ContinueMerge | None merge: The last merge, once made.
    """

    rendered: str
    replace: bool
    merge: ContinueMerge | None = None

    def __call__(self, old: str | None) -> str | None:
        """
        Make the new file text.

        :param str | None old: The file text; None when missing.
        :returns: The text to write; None when nothing would change.
        :rtype: str | None
        """
        if old is None or not old.strip():
            names = rendered_names(self.rendered)
            self.merge = ContinueMerge(self.rendered, names, (), ())
            return self.rendered
        self.merge = merge_continue_config(old, self.rendered, self.replace)
        changed = bool(self.merge.added or self.merge.replaced)
        return self.merge.text if changed else None


def write_continue_config(target: Path, rendered: str, replace: bool) -> str:
    """
    Create the file or merge into it, safely, or exit 1.

    :param Path target: The Continue config file.
    :param str rendered: The rendered document.
    :param bool replace: Whether same-name models are replaced.
    :returns: The summary to print.
    :rtype: str
    :raises typer.Exit: With code 1 if the file cannot be merged, the check
        of the new file fails or a file operation fails; the original is
        unchanged then.
    """
    edit = ContinueEdit(rendered, replace)

    def check(written: str, old: str) -> None:
        validate_continue_write(written, old, rendered)

    written = edit_file(target, edit, check, BLANK)
    return summary(target, written, labelled(edit.merge))


def labelled(merge: ContinueMerge | None) -> Labelled:
    """
    Pair each outcome label with its names.

    :param ContinueMerge | None merge: The merge of the run.
    :returns: The pairs for `summary`; empty without a merge.
    :rtype: Labelled
    """
    if merge is None:
        return ()
    return (
        ("added", merge.added),
        ("skipped (name exists; --yes replaces)", merge.skipped),
        ("replaced", merge.replaced),
    )
