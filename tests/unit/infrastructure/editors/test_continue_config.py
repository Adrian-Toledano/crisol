"""Tests for the Continue config.yaml renderer.

The file is ordered constants, classes, functions, then tests.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from crisol.domain.editors import EditorEntry
from crisol.domain.models import EditorRole, ModelCapability
from crisol.infrastructure.editors.continue_editor import (
    render_continue_config,
)

BASE_URL = "http://127.0.0.1:8080/v1"
KEY = "unused"
VERSION = "9.8.7"
GOLDEN = Path(__file__).parent / "golden" / "continue_config.yaml"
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


def parse(text: str) -> dict[str, Any]:
    """
    Parse rendered text as YAML.

    :param str text: The rendered config.
    :returns: The document.
    :rtype: dict[str, Any]
    """
    document = yaml.safe_load(text)
    assert isinstance(document, dict)
    return document


def model_of(entry: EditorEntry, **kwargs: str) -> dict[str, Any]:
    """
    Render one entry and return its item under `models`.

    :param EditorEntry entry: The entry.
    :param str kwargs: Overrides for `base_url` and `api_key`.
    :returns: The first model item.
    :rtype: dict[str, Any]
    """
    args = {"base_url": BASE_URL, "api_key": KEY, **kwargs}
    text = render_continue_config((entry,), version=VERSION, **args)
    item: dict[str, Any] = parse(text)["models"][0]
    return item


def test_top_level_keys() -> None:
    """
    The document names the config, its version and schema v1.

    :returns: None; a pass means the header keys are set and the version
        is the one passed in.
    :rtype: None
    """
    document = parse(render_continue_config((CHAT,), BASE_URL, KEY, VERSION))
    assert document["name"] == "Crisol"
    assert document["version"] == VERSION
    assert document["schema"] == "v1"


def test_chat_model_item() -> None:
    """
    A plain chat model has provider, model id, base, key and roles.

    :returns: None; a pass means every key and value is as expected.
    :rtype: None
    """
    item = model_of(CHAT)
    assert item == {
        "name": "Qwen3 8B",
        "provider": "openai",
        "model": "qwen3-8b-q4_k_m",
        "apiBase": BASE_URL,
        "apiKey": KEY,
        "roles": ["chat", "edit", "apply"],
        "defaultCompletionOptions": {"contextLength": 8192},
    }


def test_autocomplete_and_tool_use() -> None:
    """
    Roles keep the entry order and tool_use is listed as a capability.

    :returns: None; a pass means roles and capabilities are written.
    :rtype: None
    """
    item = model_of(CODER)
    assert item["roles"] == ["chat", "autocomplete"]
    assert item["capabilities"] == ["tool_use"]
    assert item["defaultCompletionOptions"] == {"contextLength": 32768}


def test_preset_entry() -> None:
    """
    A preset keeps its middle dot name and its `base:preset` model id.

    :returns: None; a pass means the name survives quoting.
    :rtype: None
    """
    item = model_of(PRESET)
    assert item["name"] == "Qwen3 8B · long"
    assert item["model"] == "qwen3-8b-q4_k_m:long"


def test_capabilities_omitted_when_empty() -> None:
    """
    An entry without capabilities has no `capabilities` key.

    :returns: None; a pass means the key is absent.
    :rtype: None
    """
    assert "capabilities" not in model_of(CHAT)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://127.0.0.1:8080/v1",
        "http://127.0.0.1:8080/v1/",
        "http://127.0.0.1:8080",
        "http://127.0.0.1:8080/",
        "http://127.0.0.1:8080/v1//",
    ],
)
def test_api_base_is_normalised_once(base_url: str) -> None:
    """
    Any form of the URL gives one `/v1` and no trailing slash.

    :param str base_url: A form of the configured URL.
    :returns: None; a pass means `apiBase` is the canonical form.
    :rtype: None
    """
    assert model_of(CHAT, base_url=base_url)["apiBase"] == BASE_URL


def test_api_key_comes_from_the_parameter() -> None:
    """
    The key written is the one passed in.

    :returns: None; a pass means no key is hard-coded.
    :rtype: None
    """
    assert model_of(CHAT, api_key="sk-other")["apiKey"] == "sk-other"


def test_leading_comments_and_still_yaml() -> None:
    """
    The text starts with instruction comments and still parses.

    :returns: None; a pass means comments mention the path and
        autocomplete, and the parsed models are intact.
    :rtype: None
    """
    text = render_continue_config(EXAMPLE, BASE_URL, KEY, VERSION)
    lines = text.splitlines()
    assert lines[0].startswith("# ")
    header = "\n".join(line for line in lines if line.startswith("#"))
    assert "~/.continue/config.yaml" in header
    assert "autocomplete" in header
    assert len(parse(text)["models"]) == 3


def test_order_and_determinism() -> None:
    """
    Items follow the entry order and the same input gives the same text.

    :returns: None; a pass means the output is stable.
    :rtype: None
    """
    text = render_continue_config(EXAMPLE, BASE_URL, KEY, VERSION)
    assert text == render_continue_config(EXAMPLE, BASE_URL, KEY, VERSION)
    names = [item["name"] for item in parse(text)["models"]]
    assert names == [entry.name for entry in EXAMPLE]


def test_golden_file() -> None:
    """
    The three-entry example matches the golden file byte for byte.

    :returns: None; a pass means the format did not drift.
    :rtype: None
    """
    text = render_continue_config(EXAMPLE, BASE_URL, KEY, VERSION)
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_long_values_are_not_wrapped_over_lines() -> None:
    """
    A long name and id stay on one line and round-trip.

    :returns: None; a pass means each long value sits on one line of the
        text and parses back unchanged.
    :rtype: None
    """
    name = " ".join(["Very", "long", "model", "name"] * 20)
    model_id = "-".join(["segment"] * 40)
    entry = EditorEntry(name, model_id, DEFAULT_ROLES, (), 8192)
    text = render_continue_config((entry,), BASE_URL, KEY, VERSION)
    assert f"name: {name}\n" in text
    assert f"model: {model_id}\n" in text
    item = parse(text)["models"][0]
    assert item["name"] == name
    assert item["model"] == model_id
