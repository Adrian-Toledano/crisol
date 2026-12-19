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
KEY = "unused"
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


def models_of(entries: tuple[EditorEntry, ...], **kwargs: str) -> Any:
    """
    Render the entries and parse the JSON.

    :param tuple[EditorEntry, ...] entries: The entries.
    :param str kwargs: Overrides for `base_url` and `api_key`.
    :returns: The parsed document.
    :rtype: Any
    """
    args = {"base_url": BASE_URL, "api_key": KEY, **kwargs}
    return json.loads(render_copilot_config(entries, **args))


def test_one_item_per_entry_in_order() -> None:
    """
    Items follow the entries, with the model id and the display name.

    :returns: None; a pass means ids and names match, in order.
    :rtype: None
    """
    items = models_of(EXAMPLE)
    assert [item["id"] for item in items] == [e.model_id for e in EXAMPLE]
    assert [item["name"] for item in items] == [e.name for e in EXAMPLE]


def test_item_keys_and_fixed_values() -> None:
    """
    An item has exactly the research keys, with the fixed values.

    :returns: None; a pass means keys, apiType, vision and url are right.
    :rtype: None
    """
    item = models_of((CODER,))[0]
    assert set(item) == {
        "id",
        "name",
        "url",
        "apiKey",
        "apiType",
        "toolCalling",
        "vision",
        "maxInputTokens",
    }
    assert item["apiType"] == "chat-completions"
    assert item["vision"] is False
    assert item["url"] == BASE_URL
    assert item["apiKey"] == KEY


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


def test_url_is_normalised_and_key_is_a_parameter() -> None:
    """
    The URL gets one `/v1` and the key is the one passed in.

    :returns: None; a pass means a bare URL and a custom key are applied.
    :rtype: None
    """
    item = models_of((CHAT,), base_url="http://host:9/", api_key="k-1")[0]
    assert item["url"] == "http://host:9/v1"
    assert item["apiKey"] == "k-1"


def test_instructions_say_where_and_what_is_unverified() -> None:
    """
    The instructions name the menu path and flag the unverified rules.

    :returns: None; a pass means the path and UNVERIFIED are present.
    :rtype: None
    """
    text = copilot_instructions()
    assert "Chat: Manage Language Models" in text
    assert "Custom Endpoint" in text
    assert "chatLanguageModels.json" in text
    assert text.count("UNVERIFIED") >= 2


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
    text = render_copilot_config(EXAMPLE, BASE_URL, KEY)
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_non_ascii_names_are_written_as_they_are() -> None:
    """
    A display name with non-ASCII characters is not escaped.

    :returns: None; a pass means the raw text holds the characters and no
        `\\u` escape.
    :rtype: None
    """
    entry = EditorEntry("Qwën 8B · lång", "a", DEFAULT_ROLES, (), 8192)
    text = render_copilot_config((entry,), BASE_URL, KEY)
    assert "Qwën 8B · lång" in text
    assert "\\u" not in text
