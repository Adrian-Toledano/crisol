"""Contract tests for the EditorIntegration port (plan commit 89).

Each test states one invariant of the port and runs against every adapter in
`EDITOR_FACTORIES`.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.editors import InvalidEditorConfig, VsCodeEdition
from tests.contracts.editor_harness import (
    BASE_URL,
    ENTRIES,
    VERSION,
    EditorHarness,
)

BLANK = "  \n"

pytestmark = pytest.mark.contract


def test_render_returns_text_that_parses_and_lists_every_model(
    editor_harness: EditorHarness,
) -> None:
    """
    The rendered text is valid in the adapter's format and names each model.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means the text parses and holds every model id.
    :rtype: None
    """
    editor = editor_harness.editor
    text = editor.render(ENTRIES, BASE_URL, VERSION)
    assert editor_harness.parse(text) is not None
    assert all(entry.model_id in text for entry in ENTRIES)
    assert text == editor.render(ENTRIES, BASE_URL, VERSION)


def test_merge_adds_the_models_and_keeps_other_entries(
    editor_harness: EditorHarness,
) -> None:
    """
    A merge appends every model and leaves the file's other entries.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means all names are added and the other entry
        survives in valid text that the adapter's own check accepts.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    merged = editor.merge(editor_harness.other, rendered, False)
    assert merged.added == tuple(entry.name for entry in ENTRIES)
    assert merged.changed
    assert editor_harness.marker in merged.text
    assert editor_harness.parse(merged.text) is not None
    editor.check(merged.text, editor_harness.other, rendered)


def test_merging_the_same_content_again_changes_nothing(
    editor_harness: EditorHarness,
) -> None:
    """
    A second merge of the same models skips them all and reports no change.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means `changed` is false, nothing is added and
        every name is skipped.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    first = editor.merge(editor_harness.other, rendered, False)
    second = editor.merge(first.text, rendered, False)
    assert not second.changed
    assert second.added == ()
    assert second.skipped == tuple(entry.name for entry in ENTRIES)


def test_check_rejects_a_write_that_lost_the_models(
    editor_harness: EditorHarness,
) -> None:
    """
    A written file without the rendered models is refused.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means `check` raises `InvalidEditorConfig` when the
        "written" text is the file as it was, with none of the models.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    other = editor_harness.other
    with pytest.raises(InvalidEditorConfig):
        editor.check(other, other, rendered)


def test_name_is_a_lowercase_word(
    editor_harness: EditorHarness,
) -> None:
    """
    The adapter has a name to select it by.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means the name is a non-empty lower-case word.
    :rtype: None
    """
    name = editor_harness.editor.name
    assert name
    assert name == name.lower()


def test_a_blank_file_stands_for_a_new_file(
    editor_harness: EditorHarness,
) -> None:
    """
    Merging into blank text gives the rendered text and adds every model.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means the text equals the rendered text, every
        name is added, the result is a change and `check` accepts it.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    merged = editor.merge(BLANK, rendered, False)
    assert merged.text == rendered
    assert merged.added == tuple(entry.name for entry in ENTRIES)
    assert merged.changed
    editor.check(merged.text, BLANK, rendered)


def test_check_rejects_a_write_that_changed_another_entry(
    editor_harness: EditorHarness,
) -> None:
    """
    A written file that altered an entry that is not Crisol's is refused.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means `check` raises `InvalidEditorConfig` when
        the other entry's marker was edited after a good merge.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    other = editor_harness.other
    merged = editor.merge(other, rendered, False)
    damaged = merged.text.replace(editor_harness.marker, "edited-model")
    assert damaged != merged.text
    with pytest.raises(InvalidEditorConfig):
        editor.check(damaged, other, rendered)


def test_merge_refuses_a_file_it_cannot_use(
    editor_harness: EditorHarness,
) -> None:
    """
    An unusable existing file is refused, not overwritten.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means `merge` raises `InvalidEditorConfig`.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    with pytest.raises(InvalidEditorConfig):
        editor.merge(editor_harness.broken, rendered, False)


def test_check_refuses_a_file_it_cannot_use(
    editor_harness: EditorHarness,
) -> None:
    """
    An unusable written file is refused.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means `check` raises `InvalidEditorConfig`.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    with pytest.raises(InvalidEditorConfig):
        editor.check(editor_harness.broken, editor_harness.other, rendered)


def test_locate_gives_the_adapters_file_under_home(
    editor_harness: EditorHarness, tmp_path: Path
) -> None:
    """
    The default file is the adapter's own file, below the home directory.

    :param EditorHarness editor_harness: The adapter under test.
    :param Path tmp_path: A scratch directory used as home.
    :returns: None; a pass means the path ends with the adapter's file name
        and lies under home.
    :rtype: None
    """
    path = editor_harness.editor.locate(
        VsCodeEdition.CODE, "linux", {}, tmp_path
    )
    assert path.name == editor_harness.file_name
    assert path.is_relative_to(tmp_path)


def test_replace_swaps_a_same_name_model_and_keeps_the_rest(
    editor_harness: EditorHarness,
) -> None:
    """
    With `replace` true the same models are replaced, not added or skipped.

    :param EditorHarness editor_harness: The adapter under test.
    :returns: None; a pass means every name is replaced, none is added or
        skipped, the other entry survives and `check` accepts the text.
    :rtype: None
    """
    editor = editor_harness.editor
    rendered = editor.render(ENTRIES, BASE_URL, VERSION)
    first = editor.merge(editor_harness.other, rendered, False)
    second = editor.merge(first.text, rendered, True)
    assert second.replaced == tuple(entry.name for entry in ENTRIES)
    assert second.added == ()
    assert second.skipped == ()
    assert editor_harness.marker in second.text
    editor.check(second.text, first.text, rendered)
