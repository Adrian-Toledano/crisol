"""Whether the local models can run an editor's agent mode.

VS Code Copilot Chat in Agent mode sends about 36k tokens (system prompt
and tool definitions) before the user types, so a tool-capable model
served with a smaller window fails with HTTP 400
`exceed_context_size_error`. The doctor check and `crisol connect` share
this decision, so they never disagree.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from crisol.domain.editors import EditorEntry
from crisol.domain.model_ids import base_of
from crisol.domain.models import ModelCapability

AGENT_CONTEXT_TOKENS = 40000
AGENT_PRESET_WINDOW = 40960
AGENT_PRESET_COMMAND = (
    f"crisol model add <id>:agent --ctx-size {AGENT_PRESET_WINDOW}"
)
AGENT_HINT = (
    "Agent mode in VS Code sends about 36k tokens before you type. If a "
    "model already has a preset with a larger window, list it with "
    "`--presets`. Otherwise add one, for example "
    f"`{AGENT_PRESET_COMMAND}`, then `crisol model apply` and `crisol "
    "connect copilot --write --presets`. A model that does not fit 8 GB "
    "at that size cannot do agent work."
)


@dataclass(frozen=True, slots=True)
class AgentContextGap:
    """
    The tool-capable models when none of them can run agent mode.

    :ivar tuple[str, ...] models: The base ids, in the order given.
    :ivar int largest: The largest window found among those models and
        their presets.
    """

    models: tuple[str, ...]
    largest: int


def agent_context_gap(
    entries: Sequence[EditorEntry],
) -> AgentContextGap | None:
    """
    Find out whether agent mode is impossible with these entries.

    Agent mode needs one tool-capable entry (a base or a preset) that
    reaches `AGENT_CONTEXT_TOKENS`. The other models may stay small.

    :param Sequence[EditorEntry] entries: The entries to judge.
    :returns: The gap when there are tool-capable entries and none reaches
        the window; None when one reaches it or none is tool-capable.
    :rtype: AgentContextGap | None
    """
    windows = base_windows(entries)
    if not windows or reaching(entries):
        return None
    largest = max(max(sizes) for sizes in windows.values())
    return AgentContextGap(tuple(windows), largest)


def describe_gap(gap: AgentContextGap) -> str:
    """
    Say which models lack the window and how large the best one is.

    :param AgentContextGap gap: The gap.
    :returns: One line naming the models and the largest window.
    :rtype: str
    """
    return (
        f"no window of {AGENT_CONTEXT_TOKENS} tokens for agent mode: "
        f"{', '.join(gap.models)} (largest {gap.largest})"
    )


def describe_ready(entries: Sequence[EditorEntry]) -> str:
    """
    Say what runs agent mode and, as information, what is too small.

    :param Sequence[EditorEntry] entries: The entries to judge.
    :returns: A line naming the entries that reach the window and the
        tool-capable bases that do not; or that no model uses tools.
    :rtype: str
    """
    ready = reaching(entries)
    if not ready:
        return "no tool-capable model, so nothing needs an agent window"
    names = ", ".join(f"{e.model_id} ({e.context_length})" for e in ready)
    message = f"agent mode works with {names}"
    ready_bases = {base_of(e.model_id) for e in ready}
    short = [
        f"{base} has {max(sizes)} only"
        for base, sizes in base_windows(entries).items()
        if base not in ready_bases
    ]
    if short:
        message = f"{message}; {'; '.join(short)}"
    return message


def reaching(entries: Sequence[EditorEntry]) -> list[EditorEntry]:
    """
    Pick the tool-capable entries that reach the agent window.

    :param Sequence[EditorEntry] entries: The entries to judge.
    :returns: The entries, in the order given.
    :rtype: list[EditorEntry]
    """
    return [
        entry
        for entry in entries
        if ModelCapability.TOOL_USE in entry.capabilities
        and entry.context_length >= AGENT_CONTEXT_TOKENS
    ]


def base_windows(entries: Sequence[EditorEntry]) -> dict[str, list[int]]:
    """
    Group the windows of the tool-capable entries by base id.

    :param Sequence[EditorEntry] entries: The entries to group.
    :returns: Each base id with the windows of it and its presets.
    :rtype: dict[str, list[int]]
    """
    windows: dict[str, list[int]] = {}
    for entry in entries:
        if ModelCapability.TOOL_USE in entry.capabilities:
            base = base_of(entry.model_id)
            windows.setdefault(base, []).append(entry.context_length)
    return windows
