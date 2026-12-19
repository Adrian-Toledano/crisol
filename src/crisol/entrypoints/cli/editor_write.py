"""The merge of `crisol connect <editor> --write`, for any editor.

The text work is the `EditorIntegration` adapter; the file work is the
shared safe write (backup, checked temp file, atomic swap). The summary
words what the merge touched.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from pathlib import Path

from crisol.application.editor_integration import EditorIntegration
from crisol.domain.editors import MergeResult
from crisol.entrypoints.cli.safe_edit import Labelled, edit_file, summary

BLANK = ""


@dataclass(slots=True)
class EditorEdit:
    """
    The edit of one run, which keeps what the merge touched.

    :ivar EditorIntegration editor: The adapter that merges.
    :ivar str rendered: The rendered text.
    :ivar bool replace: Whether same-name models are replaced.
    :ivar MergeResult | None merge: The last merge, once made.
    """

    editor: EditorIntegration
    rendered: str
    replace: bool
    merge: MergeResult | None = None

    def __call__(self, old: str | None) -> str | None:
        """
        Make the new file text.

        :param str | None old: The file text; None when missing.
        :returns: The text to write; None when nothing would change.
        :rtype: str | None
        """
        existing = BLANK if old is None else old
        self.merge = self.editor.merge(existing, self.rendered, self.replace)
        return self.merge.text if self.merge.changed else None


def write_editor_config(
    editor: EditorIntegration,
    target: Path,
    rendered: str,
    replace: bool,
    skip_label: str,
) -> str:
    """
    Create the file or merge into it, safely, or exit 1.

    :param EditorIntegration editor: The adapter for this editor.
    :param Path target: The editor's config file.
    :param str rendered: The rendered text.
    :param bool replace: Whether same-name models are replaced.
    :param str skip_label: The summary label of the skipped names.
    :returns: The summary to print.
    :rtype: str
    :raises typer.Exit: With code 1 if the file cannot be merged, the check
        of the new file fails or a file operation fails; the original is
        unchanged then.
    """
    edit = EditorEdit(editor, rendered, replace)

    def check(written: str, old: str) -> None:
        editor.check(written, old, rendered)

    written = edit_file(target, edit, check, BLANK)
    labels = labelled(edit.merge, skip_label)
    return summary(target, written, labels, notes(edit.merge))


def labelled(merge: MergeResult | None, skip_label: str) -> Labelled:
    """
    Pair each outcome label with its names.

    :param MergeResult | None merge: The merge of the run.
    :param str skip_label: The label of the skipped names.
    :returns: The pairs for `summary`; empty without a merge. Replaced
        names are listed only when the file changed.
    :rtype: Labelled
    """
    if merge is None:
        return ()
    return (
        ("added", merge.added),
        (skip_label, merge.skipped),
        ("replaced", merge.replaced if merge.changed else ()),
    )


def notes(merge: MergeResult | None) -> tuple[str, ...]:
    """
    Word the extra lines of a written file.

    :param MergeResult | None merge: The merge of the run.
    :returns: The dropped-placeholder line, or nothing.
    :rtype: tuple[str, ...]
    """
    if merge is None or not merge.dropped:
        return ()
    return (f"dropped placeholder models: {merge.dropped}",)
