"""The paste instructions that `crisol connect copilot` prints.

Text only: where the file is, how to let Crisol merge it, and what is
unverified. The format of the file is the adapter's
(`infrastructure/editors/copilot_editor.py`).

The file is ordered constants, then functions.
"""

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


def copilot_instructions() -> str:
    """
    Tell where to paste the group and what is unverified.

    :returns: The instruction text, for standard error.
    :rtype: str
    """
    return INSTRUCTIONS
