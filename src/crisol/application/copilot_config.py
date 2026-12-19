"""Render the Copilot Chat `chatLanguageModels.json` fragment (Phase 5a).

Pure functions: entries and the server URL in, JSON text out. No I/O. The
JSON is the array VS Code keeps: one customendpoint group named Crisol with
one model per entry. It takes no comments, so the paste instructions are a
separate text.

The file is ordered constants, classes, then functions.
"""

import json
from typing import Any

from crisol.application.editor_entries import EditorEntry
from crisol.application.server_url import normalise_base_url
from crisol.domain.models import ModelCapability

GROUP_NAME = "Crisol"
VENDOR = "customendpoint"
API_TYPE = "chat-completions"
INSTRUCTIONS = (
    "Paste the group above into the array of chatLanguageModels.json:\n"
    "  Linux:   ~/.config/Code/User/chatLanguageModels.json\n"
    "  macOS:   ~/Library/Application Support/Code/User/"
    "chatLanguageModels.json\n"
    "  Windows: %APPDATA%\\Code\\User\\chatLanguageModels.json\n"
    "  (or run `Chat: Manage Language Models`, Add Models, Custom Endpoint).\n"
    "Or let Crisol merge it, with a backup: `crisol connect copilot "
    "--write` (--editor insiders|vscodium, or --path for a VS Code "
    "profile).\n"
    "VS Code asks for the API key, or stores it itself; the local server "
    "does not check it, so any text such as `unused` works.\n"
    "UNVERIFIED: `maxOutputTokens` is left out because Crisol does not "
    "know it.\n"
    "UNVERIFIED: whether the server needs a key at all.\n"
    "UNVERIFIED: how well each local model calls tools.\n"
    "Chat and agent mode only: Copilot tab completion cannot use a local "
    "server.\n"
)


def render_copilot_config(
    entries: tuple[EditorEntry, ...], base_url: str
) -> str:
    """
    Render the chatLanguageModels.json group.

    :param tuple[EditorEntry, ...] entries: The models, in output order.
    :param str base_url: The server URL, with or without `/v1` or a
        trailing slash.
    :returns: The JSON text (an array with one customendpoint group,
        tab-indented like VS Code), ending in a newline. Same input, same
        text.
    :rtype: str
    """
    url = normalise_base_url(base_url)
    models = [model_item(entry, url) for entry in entries]
    group = {
        "name": GROUP_NAME,
        "vendor": VENDOR,
        "apiType": API_TYPE,
        "models": models,
    }
    return json.dumps([group], indent="\t", ensure_ascii=False) + "\n"


def copilot_instructions() -> str:
    """
    Tell where to paste the group and what is unverified.

    :returns: The instruction text, for standard error.
    :rtype: str
    """
    return INSTRUCTIONS


def model_item(entry: EditorEntry, url: str) -> dict[str, Any]:
    """
    Build the item of one entry.

    :param EditorEntry entry: The entry.
    :param str url: The normalised server URL.
    :returns: The item.
    :rtype: dict[str, Any]
    """
    return {
        "id": entry.model_id,
        "name": entry.name,
        "url": url,
        "toolCalling": ModelCapability.TOOL_USE in entry.capabilities,
        "vision": False,
        "maxInputTokens": entry.context_length,
    }
