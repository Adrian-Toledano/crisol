"""Add and change models in `models.yaml`; apply them to llama-swap.

`crisol model add` registers a base model or a preset; `crisol model set`
changes an existing one (ADR-0027). Both go through `run_edit`: plan the new
base spec, splice it into the file text, check the result parses, and write
`models.yaml`. They never touch the llama-swap config, because writing it
unloads the running model (ADR-0024, update 2026-12-18); `crisol model
apply` does that, with the helpers `generate_checked`, `config_line` and
`reload_hint` kept here. If any step fails, the files on disk are
unchanged. The file work is injected as plain functions in `EditTools`, so
this module never touches the disk.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from crisol.application.llama_swap_config import generate_llama_swap_config
from crisol.domain.hardware import Backend
from crisol.domain.model_files import ModelSource
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings

Parsed = tuple[tuple[ModelSpec, ...], SharedSettings]
COMPOSE_FILE_NAME = "compose.yaml"
APPLY_HINT = (
    "models.yaml updated; run 'crisol model apply' to load it into llama-swap"
)
BASE_ONLY_OPTIONS = (
    "alias",
    "file",
    "repo",
    "source_file",
    "revision",
    "roles",
    "sha256",
)


class ModelEditError(Exception):
    """
    The edit cannot be made. Nothing was changed on disk.
    """


@dataclass(frozen=True, slots=True)
class EditOptions:
    """
    What the user asked to set. None or empty means "not given".

    :ivar str | None alias: The short name (base models only).
    :ivar str | None file: The GGUF under the models dir (base only).
    :ivar str | None repo: The source repository (base only).
    :ivar str | None source_file: The file name in the repository.
    :ivar str | None revision: The branch, tag or commit of the source.
    :ivar int | None ctx_size: The context length in tokens.
    :ivar tuple[str, ...] flags: Raw llama-server flags. When given, they
        replace the current ones.
    :ivar tuple[ModelRole, ...] roles: Roles; when given, they replace the
        current ones (base only).
    :ivar int | None ttl: Idle seconds before unloading.
    :ivar str | None sha256: The digest to pin for the source (64 lowercase
        hex characters).
    """

    alias: str | None = None
    file: str | None = None
    repo: str | None = None
    source_file: str | None = None
    revision: str | None = None
    ctx_size: int | None = None
    flags: tuple[str, ...] = ()
    roles: tuple[ModelRole, ...] = ()
    ttl: int | None = None
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class EditRequest:
    """
    One `add` or `set` command.

    :ivar ModelId model_id: The full id, `<base>` or `<base>:<preset>`.
    :ivar EditOptions options: The values to set.
    :ivar bool create: True for `add` (the id must not exist), False for
        `set` (the id must exist).
    """

    model_id: ModelId
    options: EditOptions
    create: bool


@dataclass(frozen=True, slots=True)
class ConfigWrite:
    """
    What writing the llama-swap config did.

    :ivar bool written: True when the file changed on disk.
    :ivar bool validated: True when llama-swap accepted the candidate;
        False when it could not be checked (no running container).
    """

    written: bool
    validated: bool


@dataclass(frozen=True, slots=True)
class EditTools:
    """
    The file work behind `model add|set|remove|apply`, as plain functions.

    :ivar Callable[[], str] read_text: Reads `models.yaml`.
    :ivar Callable[[str], Parsed] parse: Parses and validates a text.
    :ivar Callable[[str, ModelSpec], str] splice: Puts a base spec into a
        text, replacing the entry with its id or appending a new one.
    :ivar Callable[[str], ConfigWrite] write_config: Validates and writes
        the generated config text (used by `model apply` only).
    :ivar Callable[[str], None] write_models: Writes `models.yaml`.
    :ivar Backend backend: "cuda" (default) or "cpu": which runner flags
        the generated config carries.
    """

    read_text: Callable[[], str]
    parse: Callable[[str], Parsed]
    splice: Callable[[str, ModelSpec], str]
    write_config: Callable[[str], ConfigWrite]
    write_models: Callable[[str], None]
    backend: Backend = "cuda"


@dataclass(frozen=True, slots=True)
class EditReport:
    """
    The outcome of an edit.

    :ivar str model_id: The full id that was added or changed.
    :ivar bool created: True for `add`.
    :ivar bool models_changed: False when the new `models.yaml` text equals
        the old one, so it was not written.
    """

    model_id: str
    created: bool
    models_changed: bool


def run_edit(tools: EditTools, request: EditRequest) -> EditReport:
    """
    Make the edit and write `models.yaml`; the config is not touched.

    :param EditTools tools: The file work.
    :param EditRequest request: The command.
    :returns: What was done.
    :rtype: EditReport
    :raises ModelEditError: If the request is wrong.
    :raises ConfigError: If the current or the new `models.yaml` is
        invalid.
    :raises OSError: If the file cannot be read or written.
    """
    text = tools.read_text()
    specs, _ = tools.parse(text)
    base = plan_edit(specs, request)
    new_text = splice_checked(tools, text, base)
    tools.parse(new_text)
    changed = new_text != text
    if changed:
        tools.write_models(new_text)
    return EditReport(str(request.model_id), request.create, changed)


def plan_edit(specs: tuple[ModelSpec, ...], request: EditRequest) -> ModelSpec:
    """
    Work out the new base spec that the request leads to.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param EditRequest request: The command.
    :returns: The base spec to write: a new base, a changed base, or the
        base with a preset added or changed.
    :rtype: ModelSpec
    :raises ModelEditError: If the id exists (add) or not (set), the
        options do not fit the id, or a value is invalid.
    """
    model_id = request.model_id
    if request.options == EditOptions():
        raise ModelEditError(f"nothing to set for '{model_id}': pass options")
    base = find_base(specs, model_id.base)
    return value_checked(
        lambda: plan_for_id(base, request),
        f"invalid value for '{model_id}'",
    )


def plan_for_id(base: ModelSpec | None, request: EditRequest) -> ModelSpec:
    """
    Plan a base or a preset, by the shape of the id.

    :param ModelSpec | None base: The registered base, if any.
    :param EditRequest request: The command.
    :returns: The spec to write.
    :rtype: ModelSpec
    :raises ValueError: If a value is invalid.
    """
    preset = request.model_id.preset
    if preset is None:
        return plan_base(base, request)
    return plan_preset(base, preset, request)


def value_checked[T](call: Callable[[], T], prefix: str) -> T:
    """
    Run the call, turning a `ValueError` into an edit error.

    :param Callable[[], T] call: The work.
    :param str prefix: The start of the error message.
    :returns: What the call returns.
    :rtype: T
    :raises ModelEditError: If the call raises `ValueError`; the message is
        the prefix, a colon and the original message.
    """
    try:
        return call()
    except ValueError as error:
        raise ModelEditError(f"{prefix}: {error}") from error


def find_base(specs: tuple[ModelSpec, ...], base_id: str) -> ModelSpec | None:
    """
    Find a registered base model by its id.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param str base_id: The id.
    :returns: The spec, or None.
    :rtype: ModelSpec | None
    """
    for spec in specs:
        if spec.runtime_id == base_id:
            return spec
    return None


def plan_base(base: ModelSpec | None, request: EditRequest) -> ModelSpec:
    """
    Plan `add` or `set` of a base model.

    :param ModelSpec | None base: The registered spec with that id, if any.
    :param EditRequest request: The command.
    :returns: The new or changed spec.
    :rtype: ModelSpec
    :raises ModelEditError: If it exists on add, or is missing on set, or
        a new id is not canonical, or required options are missing.
    :raises ValueError: If a value is invalid.
    """
    model_id = request.model_id
    if request.create:
        if base is not None:
            raise ModelEditError(
                f"'{model_id}' is already registered; use "
                f"'crisol model set {model_id}' to change it"
            )
        return new_base(model_id, request.options)
    if base is None:
        raise unknown_model(model_id)
    return change_base(base, request.options)


def new_base(model_id: ModelId, options: EditOptions) -> ModelSpec:
    """
    Build a new base spec from the options.

    :param ModelId model_id: The new id; it must be canonical.
    :param EditOptions options: The options.
    :returns: The spec. The alias is the id unless `--alias` is given and
        the role is chat unless `--role` is given.
    :rtype: ModelSpec
    :raises ModelEditError: If the id is not canonical, or `--ctx-size` or
        the file are missing.
    :raises ValueError: If a value is invalid.
    """
    if not model_id.is_canonical():
        raise ModelEditError(
            f"'{model_id}' is not a canonical id: use "
            "<family>-<size>-<quant> in lowercase, for example "
            "qwen3-8b-q4_k_m or qwen3-30b-a3b-q4_k_m"
        )
    if options.ctx_size is None:
        raise ModelEditError("a new model needs --ctx-size")
    file = options.file or options.source_file
    if file is None:
        raise ModelEditError(
            "a new model needs --file (or --repo with --source-file)"
        )
    return ModelSpec(
        alias=options.alias or model_id.base,
        runtime_id=model_id.base,
        roles=frozenset(options.roles or (ModelRole.CHAT,)),
        context_length=options.ctx_size,
        file=file,
        source=merged_source(None, file, options),
        flags=options.flags,
        ttl=options.ttl,
    )


def change_base(base: ModelSpec, options: EditOptions) -> ModelSpec:
    """
    Apply the options over an existing base spec.

    :param ModelSpec base: The registered spec.
    :param EditOptions options: The options; only the ones given change.
    :returns: The changed spec.
    :rtype: ModelSpec
    :raises ModelEditError: If a source cannot be completed.
    :raises ValueError: If a value is invalid.
    """
    file = options.file or base.file
    return replace(
        base,
        alias=options.alias or base.alias,
        roles=frozenset(options.roles) or base.roles,
        context_length=first_set(options.ctx_size, base.context_length),
        file=file,
        source=merged_source(base.source, file, options),
        flags=options.flags or base.flags,
        ttl=first_set(options.ttl, base.ttl),
    )


def first_set(new: int | None, old: int | None) -> int | None:
    """
    Pick the new number when it was given, else the old one.

    :param int | None new: The option value, or None when not given.
    :param int | None old: The current value.
    :returns: `new` unless it is None.
    :rtype: int | None
    """
    return old if new is None else new


def merged_source(
    current: ModelSource | None, file: str | None, options: EditOptions
) -> ModelSource | None:
    """
    Combine the current source with `--repo`, `--source-file`, `--revision`
    and `--sha256`.

    A new revision keeps the pin and the mirrors. A new repository or file
    drops the mirrors, and is refused when the source is pinned and no new
    `--sha256` is given: a pin belongs to one file.

    :param ModelSource | None current: The current source, if any.
    :param str | None file: The model's file, the default source file.
    :param EditOptions options: The options.
    :returns: The current source when no source option is given, else the
        new source; the file defaults to the current one, then to `file`.
    :rtype: ModelSource | None
    :raises ModelEditError: If a source option is given and there is no
        repository, or a pinned source changes file without a new pin.
    :raises ValueError: If the source is invalid.
    """
    given = (
        options.repo,
        options.source_file,
        options.revision,
        options.sha256,
    )
    if all(value is None for value in given):
        return current
    repo = options.repo or (current.repo if current else None)
    if repo is None:
        raise ModelEditError(missing_repo_message(options))
    source_file = options.source_file or (current.file if current else file)
    revision = options.revision or (current.revision if current else "main")
    source_file = source_file or ""
    if current is None:
        return ModelSource(repo, source_file, revision, options.sha256)
    moved = (repo, source_file) != (current.repo, current.file)
    if moved and current.sha256 and options.sha256 is None:
        raise ModelEditError(
            "the source is pinned and this changes its repository or file: "
            "pass --sha256 with the digest of the new file"
        )
    pin = options.sha256 or (None if moved else current.sha256)
    mirrors = () if moved else current.mirrors
    return ModelSource(repo, source_file, revision, pin, mirrors)


def missing_repo_message(options: EditOptions) -> str:
    """
    Say which option needs a repository and how to give one.

    :param EditOptions options: The options.
    :returns: The message; `--sha256` alone has its own wording.
    :rtype: str
    """
    if options.source_file is None and options.revision is None:
        return "--sha256 needs a source repository: pass --repo"
    return "--source-file and --revision need a source repository: pass --repo"


def plan_preset(
    base: ModelSpec | None, name: str, request: EditRequest
) -> ModelSpec:
    """
    Plan `add` or `set` of a preset: the base with its presets changed.

    :param ModelSpec | None base: The registered base spec, if any.
    :param str name: The preset name.
    :param EditRequest request: The command.
    :returns: The base spec with the new or changed preset.
    :rtype: ModelSpec
    :raises ModelEditError: If the base is missing, the preset exists on
        add or is missing on set, or a base-only option was given.
    :raises ValueError: If a value is invalid.
    """
    model_id = request.model_id
    check_preset_options(model_id, request.options)
    if base is None:
        raise missing_base(model_id, request.create)
    current = next((p for p in base.presets if p.name == name), None)
    if request.create and current is not None:
        raise ModelEditError(
            f"preset '{model_id}' already exists; use "
            f"'crisol model set {model_id}' to change it"
        )
    if not request.create and current is None:
        raise unknown_model(model_id)
    preset = merged_preset(name, current, request.options)
    presets = tuple(preset if p.name == name else p for p in base.presets)
    if current is None:
        presets = (*base.presets, preset)
    return replace(base, presets=presets)


def check_preset_options(model_id: ModelId, options: EditOptions) -> None:
    """
    Reject options that only a base model has.

    :param ModelId model_id: The preset id, for the message.
    :param EditOptions options: The options.
    :returns: Nothing.
    :rtype: None
    :raises ModelEditError: Naming the first base-only option given.
    """
    for name in BASE_ONLY_OPTIONS:
        if getattr(options, name):
            option = "--" + name.replace("_", "-")
            raise ModelEditError(
                f"{option} does not apply to the preset '{model_id}': a "
                "preset only takes --flag, --ctx-size and --ttl"
            )


def merged_preset(
    name: str, current: Preset | None, options: EditOptions
) -> Preset:
    """
    Build a preset from the current one and the options.

    :param str name: The preset name.
    :param Preset | None current: The current preset, if any.
    :param EditOptions options: The options; only the ones given change.
    :returns: The new preset.
    :rtype: Preset
    :raises ValueError: If a value is invalid.
    """
    if current is None:
        return Preset(name, options.flags, options.ctx_size, options.ttl)
    return Preset(
        name,
        options.flags or current.flags,
        first_set(options.ctx_size, current.context_length),
        first_set(options.ttl, current.ttl),
    )


def missing_base(model_id: ModelId, create: bool) -> ModelEditError:
    """
    Build the error for a preset whose base is not registered.

    :param ModelId model_id: The preset id.
    :param bool create: True for `add`.
    :returns: The error.
    :rtype: ModelEditError
    """
    if not create:
        return unknown_model(model_id)
    return ModelEditError(
        f"base model '{model_id.base}' is not registered: add it first "
        f"with 'crisol model add {model_id.base} ...'"
    )


def unknown_model(model_id: ModelId) -> ModelEditError:
    """
    Build the error for an id that `set` cannot find.

    :param ModelId model_id: The id.
    :returns: The error.
    :rtype: ModelEditError
    """
    return ModelEditError(
        f"unknown model '{model_id}': 'set' changes an existing model or "
        "preset. Run 'crisol model list' to see the ids, or use "
        "'crisol model add' to create one"
    )


def splice_checked(tools: EditTools, text: str, base: ModelSpec) -> str:
    """
    Splice the spec into the text, turning layout problems into errors.

    :param EditTools tools: Supplies `splice`.
    :param str text: The current `models.yaml` text.
    :param ModelSpec base: The new base spec.
    :returns: The new text.
    :rtype: str
    :raises ModelEditError: If the file layout cannot be edited.
    """
    return value_checked(
        lambda: tools.splice(text, base), "cannot edit models.yaml"
    )


def generate_checked(
    specs: tuple[ModelSpec, ...],
    shared: SharedSettings,
    backend: Backend = "cuda",
) -> str:
    """
    Generate the llama-swap config, turning its errors into edit errors.

    :param tuple[ModelSpec, ...] specs: The base specs.
    :param SharedSettings shared: The shared settings.
    :param Backend backend: The backend of the runtime.
    :returns: The config text.
    :rtype: str
    :raises ModelEditError: If `shared.base` or a context length is
        missing.
    """
    return value_checked(
        lambda: generate_llama_swap_config(specs, shared, backend),
        "cannot generate the llama-swap config",
    )


def render_report(report: EditReport, models_file: Path) -> str:
    """
    Describe the outcome for the terminal.

    :param EditReport report: The outcome.
    :param Path models_file: The edited models file.
    :returns: The text, without a trailing newline.
    :rtype: str
    """
    if not report.models_changed:
        return f"nothing changed: {report.model_id} already has these values"
    verb = "added" if report.created else "updated"
    return f"{verb} {report.model_id} in {models_file}\n{APPLY_HINT}"


def reload_hint(unloads: bool = True) -> str:
    """
    Tell what llama-swap does with the config it was just given.

    Compose mounts the config directory, so the atomic write reaches the
    container and its watcher reloads the file by itself.

    :param bool unloads: False when no model was loaded, so nothing is
        unloaded.
    :returns: The hint.
    :rtype: str
    """
    hint = "llama-swap reloads it within about 2 seconds"
    if not unloads:
        return hint
    return f"{hint}; this unloads the running model"


def migration_note() -> str:
    """
    Tell the one-time step for a container started with the old mount.

    :returns: The note, naming `crisol ui start` (`docker compose up -d`
        recreates a service whose configuration changed).
    :rtype: str
    """
    return (
        "if llama-swap was started before this change, run 'crisol ui start' "
        "once so its container is recreated with the new mount"
    )


def config_line(config: ConfigWrite, config_file: Path) -> str:
    """
    Describe what happened to the llama-swap config.

    :param ConfigWrite config: The write outcome.
    :param Path config_file: The config file.
    :returns: One line.
    :rtype: str
    """
    if not config.written:
        return f"{config_file} is already up to date"
    if config.validated:
        return f"wrote {config_file} (validated with llama-swap)"
    return (
        f"wrote {config_file}; NOT validated (no running llama-swap "
        "container), written anyway"
    )
