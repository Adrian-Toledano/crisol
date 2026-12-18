"""Remove a model's file, presets or entry (`crisol model remove`).

A removal has three independent parts: the GGUF file, the presets, and the
base entry in `models.yaml`. A full id `<base>:<preset>` removes one preset.
`run_remove` plans the request, refuses while the model is loaded or its
file is shared, and then writes in an order that leaves a consistent state
if a step fails: the llama-swap config first, then `models.yaml`, and the
file last. Every refusal happens before the first write. The file work is
injected as plain functions in `RemoveTools`, so this module never touches
the disk or the network.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from crisol.application.model_edit import (
    ConfigWrite,
    EditTools,
    ModelEditError,
    config_line,
    generate_checked,
    recreate_hint,
    splice_checked,
)
from crisol.domain.errors import ModelStoreError, ProviderError
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec

FLAGS_HINT = (
    "pass --file (delete the GGUF), --presets (delete the presets), or "
    "--all (the file, the presets and the entry); or name a preset, "
    "<base>:<preset>"
)


@dataclass(frozen=True, slots=True)
class RemoveScope:
    """
    Which parts of a base model to remove.

    :ivar bool file: Delete the GGUF file.
    :ivar bool presets: Delete every preset of the base.
    :ivar bool everything: Delete the file, the presets and the entry.
    """

    file: bool = False
    presets: bool = False
    everything: bool = False


@dataclass(frozen=True, slots=True)
class RemoveRequest:
    """
    One `remove` command.

    :ivar ModelId model_id: The full id, `<base>` or `<base>:<preset>`.
    :ivar RemoveScope scope: The parts asked for; empty for a preset id.
    """

    model_id: ModelId
    scope: RemoveScope


@dataclass(frozen=True, slots=True)
class RemoveTools:
    """
    The work `run_remove` needs, as plain functions.

    :ivar EditTools edit: Read, parse, splice and write the two files.
    :ivar Callable[[str, str], str] delete_entry: Takes a text and a base
        id, gives the text without that entry.
    :ivar Callable[[], list[str]] running_ids: The ids loaded in the
        runtime. It raises `ProviderError` when the runtime cannot be
        asked.
    :ivar Callable[[], tuple[str, ...]] file_names: The model files on
        disk.
    :ivar Callable[[str], None] remove_file: Deletes one model file.
    """

    edit: EditTools
    delete_entry: Callable[[str, str], str]
    running_ids: Callable[[], list[str]]
    file_names: Callable[[], tuple[str, ...]]
    remove_file: Callable[[str], None]


@dataclass(frozen=True, slots=True)
class RemovePlan:
    """
    What a request will do, worked out before anything is written.

    :ivar ModelSpec base: The registered base model.
    :ivar str | None preset: The one preset to drop, for a preset id.
    :ivar bool drop_presets: Drop every preset.
    :ivar bool drop_entry: Drop the base entry.
    :ivar str | None file: The GGUF to delete, if any.
    :ivar tuple[str, ...] parts: Short words for the report.
    """

    base: ModelSpec
    preset: str | None
    drop_presets: bool
    drop_entry: bool
    file: str | None
    parts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RemoveReport:
    """
    The outcome of a removal.

    :ivar str model_id: The id as given.
    :ivar tuple[str, ...] parts: What was removed, as short phrases.
    :ivar ConfigWrite | None config: What happened to the llama-swap
        config, or None when it was not regenerated.
    """

    model_id: str
    parts: tuple[str, ...]
    config: ConfigWrite | None


def run_remove(tools: RemoveTools, request: RemoveRequest) -> RemoveReport:
    """
    Check the request, then remove: config, `models.yaml`, file.

    :param RemoveTools tools: The work.
    :param RemoveRequest request: The command.
    :returns: What was done.
    :rtype: RemoveReport
    :raises ModelEditError: If the request is wrong, the model is loaded,
        the runtime cannot be asked, the file is shared or missing, the
        generated config cannot be made or is rejected, `models.yaml`
        cannot be written after the config was, or the file cannot be
        deleted after both were written; those messages say what
        already changed.
    :raises ConfigError: If the current or the new `models.yaml` is
        invalid.
    :raises OSError: If a file cannot be read or written.
    """
    text = tools.edit.read_text()
    specs, _ = tools.edit.parse(text)
    plan = plan_remove(specs, request)
    check_not_loaded(tools.running_ids, request.model_id)
    plan = settle_missing_file(tools.file_names, plan, request.scope)
    config = write_yaml_parts(tools, plan, text)
    delete_file(tools.remove_file, plan.file, config)
    return RemoveReport(str(request.model_id), plan.parts, config)


def plan_remove(
    specs: tuple[ModelSpec, ...], request: RemoveRequest
) -> RemovePlan:
    """
    Work out what the request removes.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param RemoveRequest request: The command.
    :returns: The plan.
    :rtype: RemovePlan
    :raises ModelEditError: If the id is unknown, the flags do not fit
        the id, or there is nothing to remove.
    """
    model_id, scope = request.model_id, request.scope
    base = find_registered(specs, model_id.base, model_id)
    if model_id.preset is not None:
        return plan_preset(base, model_id, scope)
    return plan_base(specs, base, scope)


def find_registered(
    specs: tuple[ModelSpec, ...], base_id: str, model_id: ModelId
) -> ModelSpec:
    """
    Find a registered base model.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param str base_id: The base id.
    :param ModelId model_id: The full id, for the message.
    :returns: The spec.
    :rtype: ModelSpec
    :raises ModelEditError: If there is no such base.
    """
    for spec in specs:
        if spec.runtime_id == base_id:
            return spec
    raise unknown_model(model_id)


def unknown_model(model_id: ModelId) -> ModelEditError:
    """
    Build the error for an id that is not registered.

    :param ModelId model_id: The id.
    :returns: The error.
    :rtype: ModelEditError
    """
    return ModelEditError(
        f"unknown model '{model_id}'. Run 'crisol model list' to see the ids"
    )


def plan_preset(
    base: ModelSpec, model_id: ModelId, scope: RemoveScope
) -> RemovePlan:
    """
    Plan the removal of one preset.

    :param ModelSpec base: The registered base.
    :param ModelId model_id: The `<base>:<preset>` id.
    :param RemoveScope scope: Must be empty.
    :returns: The plan: only the preset entry goes.
    :rtype: RemovePlan
    :raises ModelEditError: If a flag was given or the preset is unknown.
    """
    if scope != RemoveScope():
        raise ModelEditError(
            f"'{model_id}' is a preset: --file, --presets and --all apply "
            "to a base model only. Remove the preset with no flag"
        )
    names = [preset.name for preset in base.presets]
    if model_id.preset not in names:
        raise unknown_model(model_id)
    parts = (f"preset {model_id.preset}",)
    return RemovePlan(base, model_id.preset, False, False, None, parts)


def plan_base(
    specs: tuple[ModelSpec, ...], base: ModelSpec, scope: RemoveScope
) -> RemovePlan:
    """
    Plan the removal of parts of a base model.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param ModelSpec base: The registered base.
    :param RemoveScope scope: The parts asked for.
    :returns: The plan.
    :rtype: RemovePlan
    :raises ModelEditError: If no flag or a conflicting set was given, the
        base has no file or no presets for what was asked, or another
        entry uses the file.
    """
    check_scope(scope)
    drop_file = scope.file or scope.everything
    drop_presets = scope.presets or scope.everything
    if drop_presets and not base.presets and not scope.everything:
        raise ModelEditError(f"'{base.runtime_id}' has no presets to remove")
    file = file_to_delete(specs, base) if drop_file else None
    parts = describe_parts(base, file, drop_presets, scope.everything)
    return RemovePlan(base, None, drop_presets, scope.everything, file, parts)


def check_scope(scope: RemoveScope) -> None:
    """
    Reject an empty scope and `--all` mixed with the other flags.

    :param RemoveScope scope: The flags.
    :returns: Nothing.
    :rtype: None
    :raises ModelEditError: Listing the flags, or naming the conflict.
    """
    if scope == RemoveScope():
        raise ModelEditError(f"nothing to remove: {FLAGS_HINT}")
    if scope.everything and (scope.file or scope.presets):
        raise ModelEditError(
            "--all already removes the file and the presets: drop "
            "--file and --presets"
        )


def file_to_delete(specs: tuple[ModelSpec, ...], base: ModelSpec) -> str:
    """
    Give the file a base model owns, if no other entry uses it.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param ModelSpec base: The base model.
    :returns: The file name.
    :rtype: str
    :raises ModelEditError: If the base names no file, or another entry
        uses the same file.
    """
    if base.file is None:
        raise ModelEditError(
            f"'{base.runtime_id}' has no file set in models.yaml"
        )
    for other in specs:
        if other.runtime_id != base.runtime_id and other.file == base.file:
            raise ModelEditError(
                f"{base.file} is also used by '{other.runtime_id}': not "
                "deleting it"
            )
    return base.file


def describe_parts(
    base: ModelSpec, file: str | None, presets: bool, entry: bool
) -> tuple[str, ...]:
    """
    Name what a base removal takes away, for the report.

    :param ModelSpec base: The base model.
    :param str | None file: The file to delete, if any.
    :param bool presets: True when the presets go.
    :param bool entry: True when the base entry goes.
    :returns: Short phrases, in the order the report lists them.
    :rtype: tuple[str, ...]
    """
    parts: list[str] = []
    if file is not None:
        parts.append(f"file {file}")
    if presets and base.presets:
        names = ", ".join(preset.name for preset in base.presets)
        parts.append(f"presets {names}")
    if entry:
        parts.append(f"entry {base.runtime_id}")
    return tuple(parts)


def check_not_loaded(
    running_ids: Callable[[], list[str]], model_id: ModelId
) -> None:
    """
    Refuse while the model, or for a base any of its presets, is loaded.

    :param Callable[[], list[str]] running_ids: The loaded ids.
    :param ModelId model_id: The id being removed.
    :returns: Nothing.
    :rtype: None
    :raises ModelEditError: If one is loaded, or the runtime cannot be
        asked (the check is never skipped).
    """
    try:
        loaded = running_ids()
    except ProviderError as error:
        raise ModelEditError(
            f"cannot tell whether '{model_id}' is loaded: {error}. Start "
            "llama-swap and try again"
        ) from error
    for name in loaded:
        if is_affected(name, model_id):
            raise ModelEditError(
                f"'{name}' is loaded in llama-swap: unload it first with "
                "'crisol runtime unload' and try again"
            )


def is_affected(running: str, model_id: ModelId) -> bool:
    """
    Tell whether a loaded id is what the removal touches.

    :param str running: A loaded id.
    :param ModelId model_id: The id being removed.
    :returns: For a preset id, only that id; for a base, the base and any
        id starting with `<base>:`.
    :rtype: bool
    """
    if model_id.preset is not None:
        return running == str(model_id)
    return running == model_id.base or running.startswith(f"{model_id.base}:")


def settle_missing_file(
    file_names: Callable[[], tuple[str, ...]],
    plan: RemovePlan,
    scope: RemoveScope,
) -> RemovePlan:
    """
    Handle a file to delete that is not on disk, before any write.

    :param Callable[[], tuple[str, ...]] file_names: The files on disk.
    :param RemovePlan plan: The plan.
    :param RemoveScope scope: The flags given.
    :returns: The plan unchanged when the file is on disk or there is
        none; for `--all`, the plan with no file to delete and the report
        saying it was already missing.
    :rtype: RemovePlan
    :raises ModelEditError: If the file is not on disk and the request is
        not `--all`: there is nothing to delete.
    """
    file = plan.file
    if file is None or file in file_names():
        return plan
    if not scope.everything:
        raise ModelEditError(f"{file} is not on disk: nothing to delete")
    marked = tuple(
        f"{part} (already missing)" if part == f"file {file}" else part
        for part in plan.parts
    )
    return replace(plan, file=None, parts=marked)


def write_yaml_parts(
    tools: RemoveTools, plan: RemovePlan, text: str
) -> ConfigWrite | None:
    """
    Write the config, then `models.yaml`, when the plan changes them.

    :param RemoveTools tools: The work.
    :param RemovePlan plan: The plan.
    :param str text: The current `models.yaml` text.
    :returns: What happened to the config, or None for a file-only plan.
    :rtype: ConfigWrite | None
    :raises ModelEditError: If the layout cannot be edited, the config
        cannot be made or is rejected, or `models.yaml` cannot be
        written once the config was.
    :raises ConfigError: If the new `models.yaml` is invalid.
    """
    if not (plan.preset or plan.drop_presets or plan.drop_entry):
        return None
    new_text = new_models_text(tools, plan, text)
    new_specs, shared = tools.edit.parse(new_text)
    config = tools.edit.write_config(generate_checked(new_specs, shared))
    write_models_checked(tools.edit, new_text, config)
    return config


def write_models_checked(
    edit: EditTools, new_text: str, config: ConfigWrite
) -> None:
    """
    Write `models.yaml`, saying what changed already if it fails.

    :param EditTools edit: Supplies `write_models`.
    :param str new_text: The new `models.yaml` text.
    :param ConfigWrite config: What the config write did.
    :returns: Nothing.
    :rtype: None
    :raises ModelEditError: If the file cannot be written; the message
        says whether the llama-swap config was already written.
    """
    try:
        edit.write_models(new_text)
    except OSError as error:
        state = (
            "the llama-swap config was already written"
            if config.written
            else "the llama-swap config is unchanged"
        )
        raise ModelEditError(
            f"cannot write models.yaml: {error}; {state}. Fix the problem "
            "and run the command again"
        ) from error


def new_models_text(tools: RemoveTools, plan: RemovePlan, text: str) -> str:
    """
    Make the new `models.yaml` text for the plan.

    :param RemoveTools tools: The work.
    :param RemovePlan plan: The plan.
    :param str text: The current text.
    :returns: The text without the entry, the presets or the preset.
    :rtype: str
    :raises ModelEditError: If the layout cannot be edited.
    """
    if plan.drop_entry:
        return delete_checked(tools, text, plan.base.runtime_id)
    kept = tuple(p for p in plan.base.presets if p.name != plan.preset)
    if plan.drop_presets:
        kept = ()
    return splice_checked(tools.edit, text, replace(plan.base, presets=kept))


def delete_checked(tools: RemoveTools, text: str, runtime_id: str) -> str:
    """
    Delete the entry, turning layout problems into errors.

    :param RemoveTools tools: Supplies `delete_entry`.
    :param str text: The current text.
    :param str runtime_id: The base id.
    :returns: The new text.
    :rtype: str
    :raises ModelEditError: If the file layout cannot be edited.
    """
    try:
        return tools.delete_entry(text, runtime_id)
    except ValueError as error:
        raise ModelEditError(f"cannot edit models.yaml: {error}") from error


def delete_file(
    remove_file: Callable[[str], None],
    file: str | None,
    config: ConfigWrite | None,
) -> None:
    """
    Delete the file, the last step.

    :param Callable[[str], None] remove_file: Deletes a model file.
    :param str | None file: The file, if any.
    :param ConfigWrite | None config: What the config write did, or None
        when `models.yaml` and the config were not touched.
    :returns: Nothing.
    :rtype: None
    :raises ModelEditError: If the file cannot be deleted; the message
        says what already changed and to delete the file by hand.
    """
    if file is None:
        return
    try:
        remove_file(file)
    except ModelStoreError as error:
        done = (
            "nothing else was changed"
            if config is None
            else "models.yaml and the llama-swap config were already changed"
        )
        raise ModelEditError(
            f"cannot delete {file}: {error}; {done}. Delete {file} by hand"
        ) from error


def render_remove_report(report: RemoveReport, config_file: Path) -> str:
    """
    Describe the outcome for the terminal.

    :param RemoveReport report: The outcome.
    :param Path config_file: The llama-swap config file.
    :returns: The text, without a trailing newline.
    :rtype: str
    """
    lines = [f"removed {', '.join(report.parts)} of {report.model_id}"]
    if report.config is not None:
        lines.append(config_line(report.config, config_file))
        if report.config.written:
            lines.append(recreate_hint(config_file))
    return "\n".join(lines)
