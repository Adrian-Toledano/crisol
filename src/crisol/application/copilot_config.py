"""Render the Copilot Chat `chatLanguageModels.json` fragment (Phase 5a).

Pure functions: entries, the server URL and a key in, JSON text out. No
I/O. The JSON is a flat list with one item per entry; it takes no
comments, so the paste instructions are a separate text.

The file is ordered constants, classes, then functions.
"""

import json
from typing import Any

from crisol.application.continue_config import normalise_base_url
from crisol.application.editor_entries import EditorEntry
from crisol.domain.models import ModelCapability

API_TYPE = "chat-completions"
INSTRUCTIONS = (
    "Paste the JSON above into chatLanguageModels.json:\n"
    "  1. In VS Code run `Chat: Manage Language Models`.\n"
    "  2. Choose Add Models, then Custom Endpoint.\n"
    "  3. VS Code opens chatLanguageModels.json; add these items there.\n"
    "UNVERIFIED: whether `url` needs `/v1` or the full path "
    "(.../v1/chat/completions). Try the other form if models fail to load.\n"
    "UNVERIFIED: the exact file layout and whether `apiKey` accepts a "
    "plain string (llama-swap does not check it).\n"
    "Chat and agent mode only: Copilot tab completion cannot use a local "
    "server.\n"
)


def render_copilot_config(
    entries: tuple[EditorEntry, ...], base_url: str, api_key: str
) -> str:
    """
    Render the chatLanguageModels.json fragment.

    :param tuple[EditorEntry, ...] entries: The models, in output order.
    :param str base_url: The server URL, with or without `/v1` or a
        trailing slash.
    :param str api_key: The value for every `apiKey`.
    :returns: The JSON text (a list of items), ending in a newline. Same
        input, same text.
    :rtype: str
    """
    url = normalise_base_url(base_url)
    items = [model_item(entry, url, api_key) for entry in entries]
    return json.dumps(items, indent=2, ensure_ascii=False) + "\n"


def copilot_instructions() -> str:
    """
    Tell where to paste the fragment and what is unverified.

    :returns: The instruction text, for standard error.
    :rtype: str
    """
    return INSTRUCTIONS


def model_item(entry: EditorEntry, url: str, api_key: str) -> dict[str, Any]:
    """
    Build the item of one entry.

    :param EditorEntry entry: The entry.
    :param str url: The normalised server URL.
    :param str api_key: The key to write.
    :returns: The item.
    :rtype: dict[str, Any]
    """
    return {
        "id": entry.model_id,
        "name": entry.name,
        "url": url,
        "apiKey": api_key,
        "apiType": API_TYPE,
        "toolCalling": ModelCapability.TOOL_USE in entry.capabilities,
        "vision": False,
        "maxInputTokens": entry.context_length,
    }
