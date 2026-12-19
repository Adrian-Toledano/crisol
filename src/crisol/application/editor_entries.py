"""Editor model entries built from the registry (plan, Phase 5a).

A pure function: specs and shared settings in, entries out. No I/O. The
entries are what a client config (Continue, Copilot Chat) is rendered from.

Display name rule: a canonical id `<family>-<size>-<quant>` (see
`ModelId.is_canonical`) is shown as the family with its first letter
capitalized, a space, and the size with its letters uppercased:
`qwen3-8b-q4_k_m` is "Qwen3 8B" and `qwen3-30b-a3b-q4_k_m` is
"Qwen3 30B-A3B". An id that does not parse is shown as it is. When two base
models would share a name, the quant is appended in uppercase
("Qwen3 8B Q4_K_M"). A preset is "<base name> · <preset>".

The file is ordered constants, classes, then functions.
"""

from collections import Counter
from dataclasses import dataclass

from crisol.application.launch_command import (
    effective_command,
    expand,
    has_flag,
)
from crisol.application.model_names import resolve_runtime_id
from crisol.domain.model_ids import ModelId
from crisol.domain.models import (
    EditorRole,
    ModelCapability,
    ModelSpec,
    SharedSettings,
)
from crisol.domain.ports import ModelRegistry

PRESET_SEPARATOR = " · "
JINJA_FLAG = "--jinja"


@dataclass(frozen=True, slots=True)
class EditorSource:
    """
    What the entries are built from.

    :ivar ModelRegistry registry: The model catalog.
    :ivar SharedSettings shared: The shared settings (the base command).
    """

    registry: ModelRegistry
    shared: SharedSettings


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
class Selection:
    """
    Which entries to keep.

    :ivar tuple[str, ...] wanted: Resolved ids named by the user; empty
        means every model.
    :ivar bool include_presets: Whether presets are listed after their
        base. A preset named in `wanted` is listed either way.
    """

    wanted: tuple[str, ...]
    include_presets: bool


def editor_entries(
    registry: ModelRegistry,
    shared: SharedSettings,
    models: tuple[str, ...] = (),
    include_presets: bool = False,
) -> tuple[EditorEntry, ...]:
    """
    Build the editor entries, each base followed by its presets.

    :param ModelRegistry registry: The model catalog.
    :param SharedSettings shared: The shared settings (the base command).
    :param tuple[str, ...] models: Aliases or runtime ids to keep; empty
        keeps all.
    :param bool include_presets: List presets as separate entries.
    :returns: The entries in registry order.
    :rtype: tuple[EditorEntry, ...]
    :raises ValueError: If the registry is empty, or a model has no
        context length.
    :raises ModelNotFound: If a name in `models` is unknown.
    """
    specs = registry.list()
    if not specs:
        raise ValueError("the registry has no models")
    wanted = tuple(resolve_runtime_id(registry, name) for name in models)
    selection = Selection(wanted, include_presets)
    names = base_names(specs)
    entries: list[EditorEntry] = []
    for base in specs:
        for spec in expand(base):
            if keep(base, spec, selection):
                entries.append(build_entry(spec, base, names, shared))
    return tuple(entries)


def keep(base: ModelSpec, spec: ModelSpec, selection: Selection) -> bool:
    """
    Tell whether an effective spec is listed.

    :param ModelSpec base: The base spec.
    :param ModelSpec spec: The base itself or one of its merged presets.
    :param Selection selection: The user's choice.
    :returns: True when the entry is kept.
    :rtype: bool
    """
    is_preset = spec.runtime_id != base.runtime_id
    if not selection.wanted:
        return selection.include_presets or not is_preset
    if not is_preset:
        return base.runtime_id in selection.wanted
    if spec.runtime_id in selection.wanted:
        return True
    return selection.include_presets and base.runtime_id in selection.wanted


def build_entry(
    spec: ModelSpec,
    base: ModelSpec,
    names: dict[str, str],
    shared: SharedSettings,
) -> EditorEntry:
    """
    Build the entry of one effective spec.

    :param ModelSpec spec: The base itself or one of its merged presets.
    :param ModelSpec base: The base spec.
    :param dict[str, str] names: Base runtime id to display name.
    :param SharedSettings shared: The shared settings.
    :returns: The entry.
    :rtype: EditorEntry
    :raises ValueError: If the spec has no context length.
    """
    context_length = spec.context_length
    if context_length is None:
        raise ValueError(f"{spec.runtime_id}: context_length is required")
    name = names[base.runtime_id]
    if spec.runtime_id != base.runtime_id:
        preset = spec.runtime_id.removeprefix(f"{base.runtime_id}:")
        name = f"{name}{PRESET_SEPARATOR}{preset}"
    command = effective_command(spec, shared)
    return EditorEntry(
        name=name,
        model_id=spec.runtime_id,
        roles=spec.editor_roles,
        capabilities=capabilities_of(spec, command),
        context_length=context_length,
    )


def capabilities_of(
    spec: ModelSpec, command: str
) -> tuple[ModelCapability, ...]:
    """
    Pick the capabilities: the declared ones, else derived from the command.

    :param ModelSpec spec: The effective spec.
    :param str command: The effective launch command.
    :returns: The declared tuple when set (empty means none); otherwise
        `tool_use` when the command has `--jinja`.
    :rtype: tuple[ModelCapability, ...]
    """
    if spec.capabilities is not None:
        return spec.capabilities
    if has_flag(command, JINJA_FLAG):
        return (ModelCapability.TOOL_USE,)
    return ()


def base_names(specs: tuple[ModelSpec, ...]) -> dict[str, str]:
    """
    Name every base model, telling apart those that would clash.

    :param tuple[ModelSpec, ...] specs: All the registry specs.
    :returns: Runtime id to display name.
    :rtype: dict[str, str]
    """
    plain = {spec.runtime_id: display_name(spec.runtime_id) for spec in specs}
    counts = Counter(plain.values())
    return {
        runtime_id: with_quant(runtime_id, name, counts[name])
        for runtime_id, name in plain.items()
    }


def with_quant(runtime_id: str, name: str, count: int) -> str:
    """
    Append the quant to a name shared by several models.

    :param str runtime_id: The base runtime id.
    :param str name: Its display name.
    :param int count: How many models have that name.
    :returns: The name, with the uppercase quant when `count` is above 1
        and the id parses.
    :rtype: str
    """
    if count < 2 or not ModelId(runtime_id).is_canonical():
        return name
    quant = runtime_id.rsplit("-", 1)[1]
    return f"{name} {quant.upper()}"


def display_name(runtime_id: str) -> str:
    """
    Derive a readable name from a runtime id (see the module docs).

    :param str runtime_id: A base runtime id.
    :returns: The name, or the id itself when it is not canonical.
    :rtype: str
    """
    if not ModelId(runtime_id).is_canonical():
        return runtime_id
    family, rest = runtime_id.split("-", 1)
    size = rest.rsplit("-", 1)[0]
    return f"{family[:1].upper()}{family[1:]} {size.upper()}"
