"""Tests for the adapter classes that the port is satisfied by.

The pure functions have their own test files; this file covers what the
classes add: the default path, the blank-file rule and the names.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest
import yaml

from crisol.bootstrap import build_editors
from crisol.domain.editors import EditorEntry, MergeResult, VsCodeEdition
from crisol.domain.models import EditorRole
from crisol.infrastructure.editors.continue_editor import (
    API_KEY,
    ContinueIntegration,
)
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration

HOME = Path("/home/example")
BASE_URL = "http://127.0.0.1:8080"
ENTRY = EditorEntry("Alpha", "alpha-q4", (EditorRole.CHAT,), (), 4096)
BLANKS = ["", "  \n\t\n"]


def test_continue_renders_its_placeholder_key_on_every_model() -> None:
    """
    The class passes its own dummy key to the renderer.

    :returns: None; a pass means every model item has `apiKey` equal to the
        adapter's key constant.
    :rtype: None
    """
    text = ContinueIntegration().render((ENTRY,), BASE_URL, "1.0.0")
    models = yaml.safe_load(text)["models"]
    assert API_KEY
    assert [model["apiKey"] for model in models] == [API_KEY]


def test_continue_locates_its_one_file_under_home() -> None:
    """
    Continue has one default file, whatever the edition or platform.

    :returns: None; a pass means the path is `<home>/.continue/config.yaml`.
    :rtype: None
    """
    path = ContinueIntegration().locate(
        VsCodeEdition.INSIDERS, "win32", {"APPDATA": "/x"}, HOME
    )
    assert path == HOME / ".continue" / "config.yaml"


def test_copilot_locates_the_file_of_the_edition() -> None:
    """
    Copilot's default file follows the edition and the platform.

    :returns: None; a pass means the Linux Insiders path is returned.
    :rtype: None
    """
    path = CopilotIntegration().locate(
        VsCodeEdition.INSIDERS, "linux", {}, HOME
    )
    expected = HOME / ".config/Code - Insiders/User/chatLanguageModels.json"
    assert path == expected


@pytest.mark.parametrize("blank", BLANKS)
def test_continue_writes_the_rendered_text_whole_into_a_blank_file(
    blank: str,
) -> None:
    """
    A blank Continue file gets the rendered text, header comments included.

    :param str blank: A blank file text.
    :returns: None; a pass means the text is the rendered one, with every
        name added and the file marked changed.
    :rtype: None
    """
    editor = ContinueIntegration()
    rendered = editor.render((ENTRY,), BASE_URL, "1.0.0")
    result = editor.merge(blank, rendered, False)
    assert result == MergeResult(rendered, ("Alpha",), (), (), 0, True)


@pytest.mark.parametrize("blank", BLANKS)
def test_copilot_starts_a_blank_file_as_an_empty_array(blank: str) -> None:
    """
    A blank Copilot file is merged as `[]`, and checked against `[]`.

    :param str blank: A blank file text.
    :returns: None; a pass means one group is added and the check accepts
        the result with the blank original.
    :rtype: None
    """
    editor = CopilotIntegration()
    rendered = editor.render((ENTRY,), BASE_URL, "1.0.0")
    result = editor.merge(blank, rendered, False)
    assert result.added == ("Alpha",)
    assert result.changed
    editor.check(result.text, blank, rendered)


def test_continue_reports_replacement_as_a_change() -> None:
    """
    Replacing a same-name model counts as a change; skipping does not.

    :returns: None; a pass means `changed` follows added or replaced.
    :rtype: None
    """
    editor = ContinueIntegration()
    rendered = editor.render((ENTRY,), BASE_URL, "1.0.0")
    first = editor.merge("name: Mine\n", rendered, False)
    assert editor.merge(first.text, rendered, False).changed is False
    assert editor.merge(first.text, rendered, True).changed is True


def test_build_editors_gives_both_adapters_by_name() -> None:
    """
    The composition root lists the editors under their names.

    :returns: None; a pass means the keys are `continue` and `copilot` and
        each adapter reports the name it is stored under.
    :rtype: None
    """
    editors = build_editors()
    assert sorted(editors) == ["continue", "copilot"]
    assert all(name == editor.name for name, editor in editors.items())
