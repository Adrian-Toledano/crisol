"""Tests for the error messages and arguments of the registry parsers.

Each test pins the exact text of a `ConfigError`, so a changed word, a
dropped value or a wrong argument passed on is caught.

The file is ordered constants, then tests.
"""

from collections.abc import Callable
from typing import Any

import pytest

from crisol.domain.errors import ConfigError
from crisol.infrastructure.registry.fields import (
    check_keys,
    parse_capabilities,
    parse_editor_roles,
    parse_mirror,
    parse_preset,
    parse_presets,
    parse_source,
)

WHERE = "f.yaml: m"
BAD_BASE = "Bad Base"
GOOD_SOURCE = {"repo": "o/n", "file": "a.gguf"}


def message_of(call: Callable[[], Any]) -> str:
    """
    Run a call that must raise `ConfigError` and return its message.

    :param Callable[[], Any] call: The call.
    :returns: The text of the error.
    :rtype: str
    """
    with pytest.raises(ConfigError) as caught:
        call()
    return str(caught.value)


def test_check_keys_lists_the_allowed_keys_sorted() -> None:
    """
    Pin the unknown-key message.

    :returns: None; a pass means the allowed keys are joined by ", ".
    :rtype: None
    """
    text = message_of(lambda: check_keys("w", {"x": 1}, frozenset("ba")))
    assert text == "w: unknown key 'x' (expected one of a, b)"


def test_source_sha256_not_text_message_is_exact() -> None:
    """
    Pin the hint for an unquoted sha256.

    :returns: None; a pass means the whole hint text is as written.
    :rtype: None
    """
    raw = {**GOOD_SOURCE, "sha256": 12}
    text = message_of(lambda: parse_source(WHERE, raw))
    assert text == (
        f"{WHERE}: source: sha256 must be quoted text of 64 lowercase hex "
        'characters, e.g. sha256: "abc..."'
    )


def test_mirror_unknown_provider_lists_the_providers() -> None:
    """
    Pin the unknown-provider message.

    :returns: None; a pass means the providers are joined by ", ".
    :rtype: None
    """
    text = message_of(lambda: parse_mirror(WHERE, "gitlab", {}))
    assert text == (
        f"{WHERE}: unknown provider 'gitlab' "
        "(expected huggingface, modelscope)"
    )


def test_mirror_revision_not_text_message_is_exact() -> None:
    """
    Pin the message for a non-text mirror revision.

    :returns: None; a pass means the place and the key are named.
    :rtype: None
    """
    raw = {"repo": "o/n", "revision": 3}
    text = message_of(lambda: parse_mirror(WHERE, "modelscope", raw))
    assert text == f"{WHERE}: mirrors.modelscope: revision must be text"


def test_mirror_invalid_repo_message_names_the_place() -> None:
    """
    Pin the message when the domain refuses a mirror value.

    :returns: None; a pass means the place prefixes the domain reason.
    :rtype: None
    """
    raw = {"repo": "no-slash"}
    text = message_of(lambda: parse_mirror(WHERE, "modelscope", raw))
    assert text == (
        f"{WHERE}: mirrors.modelscope: repo must be owner/name: 'no-slash'"
    )


def test_presets_pass_the_base_id_to_the_name_check() -> None:
    """
    Pin that a bad base id reaches the id check of every preset.

    :returns: None; a pass means the error names the preset and the id.
    :rtype: None
    """
    text = message_of(lambda: parse_presets(WHERE, BAD_BASE, {"fast": {}}))
    assert text.startswith(
        f"{WHERE}: preset 'fast': name is not a valid id part: "
        f"model id '{BAD_BASE}:fast'"
    )


def test_preset_passes_the_base_id_to_the_name_check() -> None:
    """
    Pin that the preset builder checks the name against the base id.

    :returns: None; a pass means the bad base shows in the message.
    :rtype: None
    """
    text = message_of(lambda: parse_preset(WHERE, BAD_BASE, "fast", {}))
    assert f"model id '{BAD_BASE}:fast'" in text


def test_preset_context_length_error_names_place_and_key() -> None:
    """
    Pin the message for a bad `context_length`.

    :returns: None; a pass means the place and the exact key are named.
    :rtype: None
    """
    raw = {"context_length": "big"}
    text = message_of(lambda: parse_preset(WHERE, "base", "fast", raw))
    assert text == f"{WHERE}: context_length must be int"


def test_editor_roles_unknown_role_lists_the_roles() -> None:
    """
    Pin the unknown-role message.

    :returns: None; a pass means the roles are joined by ", ".
    :rtype: None
    """
    text = message_of(lambda: parse_editor_roles(WHERE, ["boss"]))
    assert text == (
        f"{WHERE}: unknown editor role 'boss' "
        "(expected one of chat, edit, apply, autocomplete)"
    )


def test_editor_roles_repeat_message_is_exact() -> None:
    """
    Pin the repeated-role message.

    :returns: None; a pass means the noun is "a role".
    :rtype: None
    """
    text = message_of(lambda: parse_editor_roles(WHERE, ["chat", "chat"]))
    assert text == f"{WHERE}: editor_roles must not repeat a role"


def test_capabilities_repeat_message_is_exact() -> None:
    """
    Pin the repeated-capability message.

    :returns: None; a pass means the noun is "a capability".
    :rtype: None
    """
    raw = ["tool_use", "tool_use"]
    text = message_of(lambda: parse_capabilities(WHERE, raw))
    assert text == f"{WHERE}: capabilities must not repeat a capability"


def test_capabilities_unknown_capability_lists_the_valid_ones() -> None:
    """
    Pin the unknown-capability message.

    :returns: None; a pass means the valid names follow the unknown one.
    :rtype: None
    """
    text = message_of(lambda: parse_capabilities(WHERE, ["fly"]))
    assert text == (
        f"{WHERE}: unknown capability 'fly' (expected one of tool_use)"
    )
