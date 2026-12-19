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
from crisol.domain.models import ModelCapability

AGENT_CONTEXT_TOKENS = 40000
AGENT_PRESET_COMMAND = "crisol model add <id>:agent --ctx-size 49152"
AGENT_HINT = (
    "Agent mode in VS Code sends about 36k tokens before you type. Add a "
    f"preset with a larger context, for example `{AGENT_PRESET_COMMAND}`, "
    "then `crisol model apply` and `crisol connect copilot --write "
    "--presets`. A model that does not fit 8 GB at that size cannot do "
    "agent work."
)


@dataclass(frozen=True, slots=True)
class AgentContextGap:
    """
    Tool-capable models that no entry lets an agent use.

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
    Find the tool-capable models with no window of agent size.

    A model is the base and its presets (`base:preset`). It is fine when
    one tool-capable entry of it reaches `AGENT_CONTEXT_TOKENS`.

    :param Sequence[EditorEntry] entries: The entries to judge.
    :returns: The gap, or None when every tool-capable model has a window
        that reaches it, or none is tool-capable.
    :rtype: AgentContextGap | None
    """
    windows: dict[str, list[int]] = {}
    for entry in entries:
        if ModelCapability.TOOL_USE in entry.capabilities:
            base = entry.model_id.split(":", 1)[0]
            windows.setdefault(base, []).append(entry.context_length)
    short = {
        base: sizes
        for base, sizes in windows.items()
        if max(sizes) < AGENT_CONTEXT_TOKENS
    }
    if not short:
        return None
    largest = max(max(sizes) for sizes in short.values())
    return AgentContextGap(tuple(short), largest)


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
