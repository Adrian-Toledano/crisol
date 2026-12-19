"""The types the editor integrations share (plan, Phase 5a).

Stdlib only. The adapters in `infrastructure/editors` take and return these,
and the port in `domain/ports.py` names them, so they sit below both.

The file is ordered classes only.
"""

from dataclasses import dataclass
from enum import StrEnum

from crisol.domain.models import EditorRole, ModelCapability


class VsCodeEdition(StrEnum):
    """
    A VS Code build with its own settings folder.
    """

    CODE = "code"
    INSIDERS = "insiders"
    VSCODIUM = "vscodium"


class InvalidEditorConfig(ValueError):
    """
    An editor's existing or written file cannot take or hold the models.
    """


@dataclass(frozen=True, slots=True)
class EditorEntry:
    """
    One model as an editor client lists it.

    :ivar str name: The display name, flat: a preset shows its base name.
    :ivar str model_id: The id sent to llama-swap (`<runtime_id>` or
        `<runtime_id>:<preset>`).
    :ivar tuple[EditorRole, ...] roles: The jobs the editor may give it.
    :ivar tuple[ModelCapability, ...] capabilities: What it can do.
    :ivar int context_length: Tokens of context of the effective command.
    """

    name: str
    model_id: str
    roles: tuple[EditorRole, ...]
    capabilities: tuple[ModelCapability, ...]
    context_length: int


@dataclass(frozen=True, slots=True)
class MergeResult:
    """
    The result of merging the rendered models into an editor's file.

    :ivar str text: The new file text.
    :ivar tuple[str, ...] added: Names of models appended.
    :ivar tuple[str, ...] skipped: Names of models left as they were.
    :ivar tuple[str, ...] replaced: Names of models swapped for the new one.
    :ivar int dropped: Placeholder models removed (0 when the editor has
        none).
    :ivar bool changed: Whether the text is worth writing. With `replace`
        false, merging a result again gives false. With `replace` true,
        Continue reports true when a model was added or replaced, even if
        the replacement is identical; Copilot reports whether the document
        differs.
    """

    text: str
    added: tuple[str, ...]
    skipped: tuple[str, ...]
    replaced: tuple[str, ...]
    dropped: int
    changed: bool
