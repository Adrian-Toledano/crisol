"""Tests for the pure launch command helpers.

The file is ordered constants, classes, functions, then tests.
"""

import dataclasses

import pytest

from crisol.application.launch_command import (
    build_cmd,
    effective_command,
    has_flag,
)
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings

SHARED = SharedSettings(base="/app/llama-server --jinja --parallel 1")
SPEC = ModelSpec(
    "small",
    "qwen3-1b-q8_0",
    frozenset({ModelRole.CHAT}),
    4096,
    file="a.gguf",
    flags=("--temp 0.2",),
)


def test_effective_command_expands_the_base_macro() -> None:
    """
    The macro is replaced by the shared base, model flags follow.

    :returns: Nothing. Passes when base, context and flag all appear.
    :rtype: None
    """
    command = effective_command(SPEC, SHARED)
    assert "${base}" not in command
    assert "/app/llama-server --jinja --parallel 1" in command
    assert "--ctx-size 4096" in command
    assert "--temp 0.2" in command


def test_effective_command_without_a_base_has_no_macro() -> None:
    """
    A missing shared base leaves only the model's own arguments.

    :returns: Nothing. Passes when the macro text is gone.
    :rtype: None
    """
    command = effective_command(SPEC, SharedSettings())
    assert "${base}" not in command
    assert "--ctx-size 4096" in command


def test_effective_command_needs_a_context_length() -> None:
    """
    A spec without a context length is an error.

    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    spec = ModelSpec("x", "x-1b-q8_0", frozenset({ModelRole.CHAT}), None)
    with pytest.raises(ValueError, match="context_length"):
        effective_command(spec, SHARED)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("a --jinja\n--b 1\n", True),
        ("a\n--jinja\n", True),
        ("a --no-jinja\n", False),
        ("a --jinja-x\n", False),
        ("", False),
    ],
)
def test_has_flag_matches_whole_words(command: str, expected: bool) -> None:
    """
    A flag counts only as a whole word.

    :param str command: The command text.
    :param bool expected: Whether the flag should be found.
    :returns: Nothing. Passes when the answer matches.
    :rtype: None
    """
    assert has_flag(command, "--jinja") is expected


def test_build_cmd_names_the_file_only_when_set() -> None:
    """
    A spec with a file has a `--model` line; one without has none.

    :returns: Nothing. Passes when the two commands differ in that line.
    :rtype: None
    """
    bare = dataclasses.replace(SPEC, file=None)
    with_file = build_cmd(SPEC)
    without = build_cmd(bare)
    assert "--model /models/a.gguf\n" in with_file
    assert "--model" not in without
    assert without == "${base}\n--ctx-size 4096\n--temp 0.2\n"
