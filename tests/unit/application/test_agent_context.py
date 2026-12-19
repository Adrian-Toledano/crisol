"""Tests for the agent-context decision shared by doctor and connect.

Pure functions over `EditorEntry` tuples: no registry, no I/O.

The file is ordered constants, functions, then tests.
"""

from crisol.application.agent_context import (
    AGENT_CONTEXT_TOKENS,
    AGENT_PRESET_COMMAND,
    AGENT_PRESET_WINDOW,
    agent_context_gap,
    describe_ready,
)
from crisol.domain.editors import EditorEntry
from crisol.domain.models import ModelCapability

TOOLS = (ModelCapability.TOOL_USE,)
SMALL = 16384
BIG = 49152


def entry(
    model_id: str,
    context_length: int,
    capabilities: tuple[ModelCapability, ...] = TOOLS,
) -> EditorEntry:
    """
    Build one entry.

    :param str model_id: The id (`base` or `base:preset`).
    :param int context_length: Its window.
    :param tuple[ModelCapability, ...] capabilities: What it can do.
    :returns: The entry.
    :rtype: EditorEntry
    """
    return EditorEntry(model_id, model_id, (), capabilities, context_length)


def test_the_constant_is_the_agent_prompt_size_with_room() -> None:
    """
    The window an agent needs is above the 36k prompt VS Code sends.

    :returns: None. A pass means the constant is 40000.
    :rtype: None
    """
    assert AGENT_CONTEXT_TOKENS == 40000


def test_no_gap_when_a_preset_reaches_the_window() -> None:
    """
    A base below the window is fine when its preset reaches it.

    :returns: None. A pass means no gap.
    :rtype: None
    """
    entries = (entry("a", SMALL), entry("a:agent", BIG))
    assert agent_context_gap(entries) is None


def test_no_gap_when_the_base_reaches_the_window() -> None:
    """
    A base that is large enough needs no preset.

    :returns: None. A pass means no gap.
    :rtype: None
    """
    assert agent_context_gap((entry("a", BIG),)) is None


def test_gap_names_the_models_and_the_largest_window() -> None:
    """
    Models with no entry that reaches it are named once, with the largest.

    :returns: None. A pass means two bases and the largest window found.
    :rtype: None
    """
    entries = (
        entry("a", SMALL),
        entry("a:long", 32768),
        entry("b", SMALL),
    )
    gap = agent_context_gap(entries)
    assert gap is not None
    assert gap.models == ("a", "b")
    assert gap.largest == 32768


def test_one_entry_that_reaches_satisfies_every_model() -> None:
    """
    Agent mode needs one model, not all of them.

    :returns: None. A pass means no gap although base b stays small.
    :rtype: None
    """
    entries = (entry("a", BIG), entry("b", SMALL))
    assert agent_context_gap(entries) is None


def test_ready_message_names_the_entry_and_the_short_bases() -> None:
    """
    The PASS message says what works and, as information, what does not.

    :returns: None. A pass means the entry that reaches and the short base
        are both named with their windows.
    :rtype: None
    """
    entries = (entry("a", SMALL), entry("a:agent", BIG), entry("b", SMALL))
    message = describe_ready(entries)
    assert "a:agent (49152)" in message
    assert "b has 16384 only" in message
    assert "a has" not in message


def test_ready_message_has_no_short_part_when_all_reach() -> None:
    """
    With nothing short there is nothing to add.

    :returns: None. A pass means no "only" in the message.
    :rtype: None
    """
    message = describe_ready((entry("a", BIG),))
    assert "a (49152)" in message
    assert "only" not in message


def test_ready_message_without_tool_models_says_so() -> None:
    """
    No tool-capable model: there is nothing to size.

    :returns: None. A pass means the message says no model uses tools.
    :rtype: None
    """
    assert "no tool-capable" in describe_ready((entry("a", SMALL, ()),))


def test_models_without_tool_use_are_ignored() -> None:
    """
    A model that cannot call tools is not an agent candidate.

    :returns: None. A pass means no gap.
    :rtype: None
    """
    assert agent_context_gap((entry("a", SMALL, ()),)) is None


def test_a_preset_without_tool_use_does_not_count() -> None:
    """
    Only a tool-capable entry that reaches the window satisfies a model.

    :returns: None. A pass means the base is still a gap.
    :rtype: None
    """
    entries = (entry("a", SMALL), entry("a:big", BIG, ()))
    gap = agent_context_gap(entries)
    assert gap is not None
    assert gap.models == ("a",)


def test_the_window_itself_is_enough() -> None:
    """
    A context exactly at the constant reaches it.

    :returns: None. A pass means no gap.
    :rtype: None
    """
    assert agent_context_gap((entry("a", AGENT_CONTEXT_TOKENS),)) is None


def test_no_entries_is_no_gap() -> None:
    """
    Nothing to judge, nothing to warn about.

    :returns: None. A pass means no gap.
    :rtype: None
    """
    assert agent_context_gap(()) is None


def test_the_suggested_preset_reaches_the_threshold() -> None:
    """
    Following the suggested command gives a window that is big enough.

    :returns: None. A pass means the size in the command is at least the
        agent window and is the named constant.
    :rtype: None
    """
    assert AGENT_PRESET_WINDOW >= AGENT_CONTEXT_TOKENS
    assert AGENT_PRESET_COMMAND.endswith(f"--ctx-size {AGENT_PRESET_WINDOW}")
