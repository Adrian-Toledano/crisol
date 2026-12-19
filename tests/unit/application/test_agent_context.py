"""Tests for the agent-context decision shared by doctor and connect.

Pure functions over `EditorEntry` tuples: no registry, no I/O.

The file is ordered constants, functions, then tests.
"""

from crisol.application.agent_context import (
    AGENT_CONTEXT_TOKENS,
    agent_context_gap,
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


def test_a_base_that_reaches_does_not_hide_one_that_does_not() -> None:
    """
    Each base is judged on its own.

    :returns: None. A pass means only the small base is named.
    :rtype: None
    """
    entries = (entry("a", BIG), entry("b", SMALL))
    gap = agent_context_gap(entries)
    assert gap is not None
    assert gap.models == ("b",)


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
