"""Contract tests for the EditorIntegration port (plan commit 89).

Each test states one invariant of the port and runs against every adapter in
`EDITOR_FACTORIES`.

The file is ordered constants, then tests.
"""

import pytest

from crisol.domain import ports
from crisol.domain.editors import InvalidEditorConfig
from tests.contracts.editor_harness import (
    BASE_URL,
    ENTRIES,
    VERSION,
    EditorHarness,
)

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


def test_the_port_is_declared_with_the_other_ports() -> None:
    """
    Check that `EditorIntegration` is in `crisol.domain.ports`.

    :returns: None; a pass means the port is importable from the domain and
        its module is the ports module.
    :rtype: None
    """
    assert ports.EditorIntegration.__module__ == "crisol.domain.ports"
