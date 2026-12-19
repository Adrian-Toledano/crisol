"""What a contract test needs to know about one EditorIntegration.

Each adapter describes itself with an `EditorHarness` and is listed in
`EDITOR_FACTORIES` so the contract suite picks it up.

The file is ordered constants, classes, then functions.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import yaml

from crisol.domain.editors import EditorEntry
from crisol.domain.models import EditorRole, ModelCapability
from crisol.domain.ports import EditorIntegration
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration

BASE_URL = "http://127.0.0.1:8080"
VERSION = "1.2.3"
ENTRIES = (
    EditorEntry(
        "Alpha 8B",
        "alpha-8b-q4_k_m",
        (EditorRole.CHAT,),
        (ModelCapability.TOOL_USE,),
        8192,
    ),
    EditorEntry("Beta 1B", "beta-1b-q4_k_m", (EditorRole.CHAT,), (), 4096),
)
CONTINUE_OTHER = (
    "name: Mine\n"
    "version: 0.0.1\n"
    "schema: v1\n"
    "models:\n"
    "  - name: Other\n"
    "    provider: ollama\n"
    "    model: other-model\n"
)
CONTINUE_BROKEN = "models: [unclosed\n"
COPILOT_BROKEN = '[{"name": '
COPILOT_OTHER = json.dumps(
    [
        {
            "name": "Other",
            "vendor": "customendpoint",
            "models": [{"id": "other-model", "name": "Other"}],
        }
    ],
    indent="\t",
)


@dataclass(frozen=True, slots=True)
class EditorHarness:
    """
    One adapter, ready for the contract tests.

    :ivar EditorIntegration editor: The adapter.
    :ivar Callable[[str], Any] parse: Parses text in the adapter's format;
        raises when the text is not valid.
    :ivar str other: An existing file with one entry that is not Crisol's.
    :ivar str marker: A string that is in `other` and must survive a merge.
    :ivar str broken: Text the adapter cannot use as a file.
    :ivar str file_name: The name of the file the adapter reads.
    """

    editor: EditorIntegration
    parse: Callable[[str], Any]
    other: str
    marker: str
    broken: str
    file_name: str


@dataclass(frozen=True, slots=True)
class EditorFactory:
    """
    A named way to build an `EditorHarness`.

    :ivar str name: Label shown in the test ids.
    :ivar Callable[[], EditorHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the adapter needs real infrastructure.
    """

    name: str
    build: Callable[[], EditorHarness]
    slow: bool = False


def build_continue_harness() -> EditorHarness:
    """
    Describe the Continue adapter.

    :returns: A harness that parses YAML.
    :rtype: EditorHarness
    """
    return EditorHarness(
        ContinueIntegration(),
        yaml.safe_load,
        CONTINUE_OTHER,
        "other-model",
        CONTINUE_BROKEN,
        "config.yaml",
    )


def build_copilot_harness() -> EditorHarness:
    """
    Describe the Copilot adapter.

    :returns: A harness that parses JSON.
    :rtype: EditorHarness
    """
    return EditorHarness(
        CopilotIntegration(),
        json.loads,
        COPILOT_OTHER,
        "other-model",
        COPILOT_BROKEN,
        "chatLanguageModels.json",
    )


EDITOR_FACTORIES: list[EditorFactory] = [
    EditorFactory("continue", build_continue_harness),
    EditorFactory("copilot", build_copilot_harness),
]
