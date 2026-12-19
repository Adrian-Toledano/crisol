"""Tests for the Copilot chatLanguageModels.json renderer.

The file is ordered constants, classes, functions, then tests.
"""

import json
from pathlib import Path
from typing import Any

from crisol.application.copilot_config import (
    copilot_instructions,
    render_copilot_config,
)
from crisol.application.editor_entries import EditorEntry
from crisol.domain.models import EditorRole, ModelCapability

BASE_URL = "http://127.0.0.1:8080/v1"
GOLDEN = Path(__file__).parent / "golden" / "copilot_config.json"
DEFAULT_ROLES = (EditorRole.CHAT, EditorRole.EDIT, EditorRole.APPLY)
CHAT = EditorEntry("Qwen3 8B", "qwen3-8b-q4_k_m", DEFAULT_ROLES, (), 8192)
CODER = EditorEntry(
    "Qwen3 30B-A3B",
    "qwen3-30b-a3b-q4_k_m",
    (EditorRole.CHAT, EditorRole.AUTOCOMPLETE),
    (ModelCapability.TOOL_USE,),
    32768,
)
PRESET = EditorEntry(
    "Qwen3 8B · long", "qwen3-8b-q4_k_m:long", DEFAULT_ROLES, (), 32768
)
EXAMPLE = (CHAT, CODER, PRESET)


def group_of(entries: tuple[EditorEntry, ...], **kwargs: str) -> Any:
    """
    Render the entries and parse the JSON.

    :param tuple[EditorEntry, ...] entries: The entries.
    :param str kwargs: An override for `base_url`.
    :returns: The parsed document (an array of groups).
    :rtype: Any
    """
    args = {"base_url": BASE_URL, **kwargs}
    return json.loads(render_copilot_config(entries, **args))


def models_of(entries: tuple[EditorEntry, ...], **kwargs: str) -> Any:
    """
    Render the entries and read the models of the one group.

    :param tuple[EditorEntry, ...] entries: The entries.
    :param str kwargs: An override for `base_url`.
    :returns: The `models` list.
    :rtype: Any
    """
    return group_of(entries, **kwargs)[0]["models"]


def test_one_group_with_the_vscode_shape() -> None:
    """
    The document is an array of one customendpoint group named Crisol.

    :returns: None; a pass means the group keys and values are right and
        there is no apiKey.
    :rtype: None
    """
    document = group_of(EXAMPLE)
    assert len(document) == 1
    assert document[0] == {
        "name": "Crisol",
        "vendor": "customendpoint",
        "apiType": "chat-completions",
        "models": document[0]["models"],
    }


def test_one_model_per_entry_in_order() -> None:
    """
    Models follow the entries, with the model id and the display name.

    :returns: None; a pass means ids and names match, in order.
    :rtype: None
    """
    items = models_of(EXAMPLE)
    assert [item["id"] for item in items] == [e.model_id for e in EXAMPLE]
    assert [item["name"] for item in items] == [e.name for e in EXAMPLE]


def test_model_keys_and_fixed_values() -> None:
    """
    A model has exactly the keys VS Code writes, minus the unknown limit.

    :returns: None; a pass means keys, vision and url are right, and there
        is no apiKey, apiType or maxOutputTokens on the model.
    :rtype: None
    """
    item = models_of((CODER,))[0]
    assert set(item) == {
        "id",
        "name",
        "url",
        "toolCalling",
        "vision",
        "maxInputTokens",
    }
    assert item["vision"] is False
    assert item["url"] == BASE_URL


def test_tool_calling_follows_the_capability() -> None:
    """
    `toolCalling` is true only for an entry with tool_use.

    :returns: None; a pass means true for the coder, false for the chat.
    :rtype: None
    """
    chat, coder = models_of((CHAT, CODER))
    assert coder["toolCalling"] is True
    assert chat["toolCalling"] is False


def test_max_input_tokens_is_the_context_length() -> None:
    """
    `maxInputTokens` carries each entry's context length.

    :returns: None; a pass means 8192 and 32768 appear.
    :rtype: None
    """
    items = models_of((CHAT, CODER))
    assert [item["maxInputTokens"] for item in items] == [8192, 32768]


def test_url_is_normalised() -> None:
    """
    The URL gets one `/v1` and no trailing slash.

    :returns: None; a pass means a bare URL ends in `/v1`.
    :rtype: None
    """
    item = models_of((CHAT,), base_url="http://host:9/")[0]
    assert item["url"] == "http://host:9/v1"


def test_the_fragment_carries_no_key() -> None:
    """
    The printed fragment never holds an apiKey, at any level.

    :returns: None; a pass means the text has no `apiKey`.
    :rtype: None
    """
    assert "apiKey" not in render_copilot_config(EXAMPLE, BASE_URL)


def test_instructions_say_where_and_what_is_unverified() -> None:
    """
    The instructions name the file, the key and the unverified limits.

    :returns: None; a pass means the file, a per-platform path, the key
        advice and the three UNVERIFIED notes are present.
    :rtype: None
    """
    text = copilot_instructions()
    assert "chatLanguageModels.json" in text
    assert "~/.config/Code/User" in text
    assert "unused" in text
    assert "maxOutputTokens" in text
    assert text.count("UNVERIFIED") == 3
    assert "connect copilot --write" in text


def test_instructions_say_tab_completion_cannot_use_a_local_server() -> None:
    """
    The instructions warn that Copilot tab completion has no local server.

    :returns: None; a pass means the warning phrase is present.
    :rtype: None
    """
    text = copilot_instructions()
    assert "tab completion cannot use a local server" in text


def test_golden_file() -> None:
    """
    The three-entry example matches the golden file byte for byte.

    :returns: None; a pass means the output equals the golden file.
    :rtype: None
    """
    text = render_copilot_config(EXAMPLE, BASE_URL)
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_non_ascii_names_are_written_as_they_are() -> None:
    """
    A display name with non-ASCII characters is not escaped.

    :returns: None; a pass means the raw text holds the characters and no
        `\\u` escape.
    :rtype: None
    """
    entry = EditorEntry("Qwën 8B · lång", "a", DEFAULT_ROLES, (), 8192)
    text = render_copilot_config((entry,), BASE_URL)
    assert "Qwën 8B · lång" in text
    assert "\\u" not in text
