"""Model entities: project-level metadata about the models in use."""

from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum

from crisol.domain.model_files import ModelSource
from crisol.domain.model_ids import join_id

PRESET_SEPARATOR = ":"
"""Joins a base model id and a preset name: `<base>:<preset>`."""


class ModelRole(StrEnum):
    """
    A job a model is meant for.
    """

    CHAT = "chat"
    CODE = "code"
    CRITIC = "critic"


class EditorRole(StrEnum):
    """
    A job an editor client may give a model, named as Continue names it.

    Separate from `ModelRole`: that says what a model is for in Crisol,
    this says what an editor may use it for.
    """

    CHAT = "chat"
    EDIT = "edit"
    APPLY = "apply"
    AUTOCOMPLETE = "autocomplete"


class ModelCapability(StrEnum):
    """
    Something a model can do that an editor client must be told about.
    """

    TOOL_USE = "tool_use"


DEFAULT_EDITOR_ROLES = (EditorRole.CHAT, EditorRole.EDIT, EditorRole.APPLY)


@dataclass(frozen=True, slots=True)
class Preset:
    """
    A named set of launch flags for a base model (ADR-0027).

    It holds only what differs from its base; everything else is inherited.

    :ivar str name: The preset name, the part after `:` in a model id. Not
        blank.
    :ivar tuple[str, ...] flags: Extra llama-server flags, appended after
        the base flags (a later flag wins), passed through as written.
    :ivar int | None context_length: Replaces the base context when set, at
        least 1; None inherits it.
    :ivar int | None ttl: Replaces the base ttl (idle seconds before
        unloading) when set, at least 1; None inherits it.
    """

    name: str
    flags: tuple[str, ...]
    context_length: int | None
    ttl: int | None = None

    def __post_init__(self) -> None:
        """
        Validate the preset.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if self.context_length is not None and self.context_length < 1:
            raise ValueError("context_length must be at least 1")
        if self.ttl is not None and self.ttl < 1:
            raise ValueError("ttl must be at least 1")


@dataclass(frozen=True, slots=True)
class SharedSettings:
    """
    Values common to every generated runtime entry (ADR-0024).

    :ivar str | None base: The launch command macro shared by all models,
        or None when the file does not set one.
    :ivar int | None health_check_timeout: Seconds to wait for a model to
        load, at least 1, or None.
    :ivar int | None ttl: The default idle seconds before unloading, at
        least 1, or None.
    """

    base: str | None = None
    health_check_timeout: int | None = None
    ttl: int | None = None

    def __post_init__(self) -> None:
        """
        Validate the settings.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a number is below 1. The message names the
            field.
        """
        if self.base is not None and not self.base.strip():
            raise ValueError("base must not be blank")
        for name in ("health_check_timeout", "ttl"):
            value = getattr(self, name)
            if value is not None and value < 1:
                raise ValueError(f"{name} must be at least 1")


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """
    What the project knows about one model.

    :ivar str alias: The short name people use, unique in a registry. Not
        blank.
    :ivar str runtime_id: The id the inference server knows the model by. Not
        blank.
    :ivar frozenset[ModelRole] roles: The jobs the model is meant for. Not
        empty.
    :ivar int | None context_length: Tokens of context, at least 1, or None
        when unknown.
    :ivar str | None file: The GGUF file name under the models directory,
        or None when not set. Not blank when given.
    :ivar ModelSource | None source: Where `pull` fetches the file from, or
        None.
    :ivar tuple[str, ...] flags: Raw extra llama-server flags, passed
        through as written.
    :ivar tuple[Preset, ...] presets: The model's presets. Empty on an
        effective (merged) spec.
    :ivar int | None ttl: Idle seconds before the engine unloads the model,
        at least 1, or None to use the shared default. Precedence: preset
        ttl, then model ttl, then `shared.ttl`.
    :ivar tuple[EditorRole, ...] editor_roles: The jobs an editor client may
        give the model. Not empty, no repeats. Defaults to chat, edit and
        apply.
    :ivar tuple[ModelCapability, ...] | None capabilities: What the model
        can do for an editor client. No repeats. None (the default) means
        not declared: the application derives it from the llama-server
        command. An empty tuple is an explicit opt-out: no capability.
    """

    alias: str
    runtime_id: str
    roles: frozenset[ModelRole]
    context_length: int | None
    file: str | None = None
    source: ModelSource | None = None
    flags: tuple[str, ...] = ()
    presets: tuple[Preset, ...] = ()
    ttl: int | None = None
    editor_roles: tuple[EditorRole, ...] = DEFAULT_EDITOR_ROLES
    capabilities: tuple[ModelCapability, ...] | None = None

    def __post_init__(self) -> None:
        """
        Validate the spec.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.alias.strip():
            raise ValueError("alias must not be blank")
        if not self.runtime_id.strip():
            raise ValueError("runtime_id must not be blank")
        if not self.roles:
            raise ValueError("roles must not be empty")
        if self.context_length is not None and self.context_length < 1:
            raise ValueError("context_length must be at least 1")
        if self.file is not None and not self.file.strip():
            raise ValueError("file must not be blank")
        if self.ttl is not None and self.ttl < 1:
            raise ValueError("ttl must be at least 1")
        self.check_editor_fields()

    def check_editor_fields(self) -> None:
        """
        Validate the editor roles and capabilities.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the roles are empty or a value repeats.
        """
        if not self.editor_roles:
            raise ValueError("editor_roles must not be empty")
        if len(set(self.editor_roles)) != len(self.editor_roles):
            raise ValueError("editor_roles must not repeat a role")
        found = self.capabilities
        if found is not None and len(set(found)) != len(found):
            raise ValueError("capabilities must not repeat a capability")

    def effective_ttl(self, shared_ttl: int | None) -> int | None:
        """
        Pick the ttl to write for this spec.

        On a merged spec the preset ttl already replaced the model one, so
        the order is preset, then model, then the shared default.

        :param int | None shared_ttl: The `shared.ttl` default, or None.
        :returns: The spec ttl, else the shared one, else None.
        :rtype: int | None
        """
        return self.ttl if self.ttl is not None else shared_ttl

    def with_preset(self, name: str) -> "ModelSpec":
        """
        Build the effective spec of one preset.

        The alias and runtime id get `:<name>`, the preset flags follow the
        base flags, a preset context and ttl replace the base ones, and the
        rest is inherited. The result has no presets.

        :param str name: The preset name.
        :returns: The merged spec.
        :rtype: ModelSpec
        :raises KeyError: If the spec has no preset with that name.
        """
        for preset in self.presets:
            if preset.name == name:
                return self._merged(preset)
        raise KeyError(name)

    def _merged(self, preset: Preset) -> "ModelSpec":
        """
        Apply one preset over this spec.

        :param Preset preset: One of this spec's presets.
        :returns: The merged spec.
        :rtype: ModelSpec
        """
        context = preset.context_length or self.context_length
        ttl = preset.ttl if preset.ttl is not None else self.ttl
        return replace(
            self,
            alias=join_id(self.alias, preset.name),
            runtime_id=join_id(self.runtime_id, preset.name),
            context_length=context,
            flags=self.flags + preset.flags,
            ttl=ttl,
            presets=(),
        )


@dataclass(frozen=True, slots=True)
class RunningModel:
    """
    A model that the inference engine currently has loaded.

    :ivar str id: The id the engine knows the model by. Not blank.
    :ivar str state: The engine's own word for its state, for example
        "ready". It is passed through, never interpreted.
    :ivar timedelta | None ttl: The idle time after which the engine
        unloads the model, or None when it never does (no ttl, or a ttl of
        zero). A never-unloading model makes `doctor` warn (ADR-0005). It is
        the configured value, not the time left. Never negative.
    """

    id: str
    state: str
    ttl: timedelta | None

    def __post_init__(self) -> None:
        """
        Validate the model.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.id.strip():
            raise ValueError("id must not be blank")
        if self.ttl is not None and self.ttl < timedelta(0):
            raise ValueError("ttl must not be negative")


@dataclass(frozen=True, slots=True)
class ServedModel:
    """
    One entry of the engine's model list, as the engine advertises it.

    :ivar str id: The id clients send as `model`. Not blank.
    :ivar frozenset[str] capabilities: The names the engine marks true, for
        example "function_calling". Empty when the entry shows none.
    :ivar int | None context_length: The advertised context window in
        tokens, or None when the entry does not show one.
    """

    id: str
    capabilities: frozenset[str]
    context_length: int | None

    def __post_init__(self) -> None:
        """
        Validate the entry.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the id is blank.
        """
        if not self.id.strip():
            raise ValueError("id must not be blank")


class ProbeOutcome(StrEnum):
    """
    How one deep probe of the engine ended.

    :cvar PASS: The engine answered as the editor needs.
    :cvar UNSUPPORTED: The engine said clearly it does not offer this.
    :cvar FAIL: Anything else: wrong status, wrong shape, no answer.
    """

    PASS = "pass"
    UNSUPPORTED = "unsupported"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """
    The result of one deep probe.

    :ivar str name: The probe name, for example "chat-stream".
    :ivar ProbeOutcome outcome: How it ended.
    :ivar str detail: A short reason: a status code or what was missing.
    """

    name: str
    outcome: ProbeOutcome
    detail: str


@dataclass(frozen=True, slots=True)
class ConfiguredModel:
    """
    A model as the engine's configuration file declares it.

    :ivar str id: The id the engine knows the model by. Not blank.
    :ivar timedelta | None ttl: The EFFECTIVE idle time after which the
        engine unloads the model, once the engine's global default is
        applied, or None when the model never unloads. Never negative.
    :ivar str | None cmd: The launch command with the engine config's
        macros already expanded, or None when the source does not know it.
        Not blank when given. It is what the bench fingerprints (ADR-0020).
    """

    id: str
    ttl: timedelta | None
    cmd: str | None = None

    def __post_init__(self) -> None:
        """
        Validate the model.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.id.strip():
            raise ValueError("id must not be blank")
        if self.ttl is not None and self.ttl < timedelta(0):
            raise ValueError("ttl must not be negative")
        if self.cmd is not None and not self.cmd.strip():
            raise ValueError("cmd must not be blank")
