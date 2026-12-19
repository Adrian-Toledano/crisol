"""Tests for the paste instructions of `connect copilot`.

The file is ordered tests only.
"""

from crisol.application.copilot_instructions import copilot_instructions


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
