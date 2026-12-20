"""The scratch preset `<model>:tune` (Phase 7, ADR-0035).

`tune run` reaches the server through ONE preset named `tune` on the model
under test. The name is reserved: `named_preset` refuses it. A crash can
leave the preset behind, so the next start looks for leftovers, reports
them and removes them. All edits go through `model_edit` and
`model_remove`; this module only chooses the id and the values.

The file is ordered constants, then functions.
"""

from crisol.application.model_edit import (
    EditOptions,
    EditRequest,
    EditTools,
    ModelEditError,
    find_base,
    run_edit,
)
from crisol.application.model_remove import (
    RemoveRequest,
    RemoveScope,
    RemoveTools,
    run_remove,
)
from crisol.application.tuning.tools import TuneError
from crisol.config.settings import ConfigError
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec, Preset
from crisol.domain.tuning import RunSetting

SCRATCH_NAME = "tune"


def scratch_id(model: str) -> ModelId:
    """
    Build the id of the scratch preset of a model.

    :param str model: The base model id.
    :returns: `<model>:tune`.
    :rtype: ModelId
    """
    return ModelId(model, SCRATCH_NAME)


def find_leftovers(edit: EditTools) -> tuple[str, ...]:
    """
    List the scratch presets that exist in `models.yaml`.

    :param EditTools edit: Reads and parses `models.yaml`.
    :returns: The ids, in file order; empty when the file is clean.
    :rtype: tuple[str, ...]
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If the file cannot be read.
    """
    specs, _ = edit.parse(edit.read_text())
    return tuple(
        str(scratch_id(spec.runtime_id))
        for spec in specs
        if any(preset.name == SCRATCH_NAME for preset in spec.presets)
    )


def clean_leftovers(tools: RemoveTools) -> tuple[str, ...]:
    """
    Remove every scratch preset left by an earlier run.

    :param RemoveTools tools: The model file work.
    :returns: The ids that were removed; empty when there were none.
    :rtype: tuple[str, ...]
    :raises ModelEditError: If a removal fails.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If the file cannot be read.
    """
    found = find_leftovers(tools.edit)
    for text in found:
        request = RemoveRequest(ModelId.parse(text), RemoveScope())
        run_remove(tools, request)
    return found


def clean_scratch(tools: RemoveTools, model: str) -> bool:
    """
    Remove the scratch preset of one model, if it exists.

    :param RemoveTools tools: The model file work.
    :param str model: The base model id.
    :returns: True when a preset was removed.
    :rtype: bool
    :raises ModelEditError: If the removal fails.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If the file cannot be read.
    """
    target = str(scratch_id(model))
    if target not in find_leftovers(tools.edit):
        return False
    run_remove(tools, RemoveRequest(scratch_id(model), RemoveScope()))
    return True


def apply_setting(
    tools: RemoveTools, model: str, setting: RunSetting
) -> ModelId:
    """
    Make the scratch preset of a model hold exactly this setting.

    The preset is created when it is missing. `model_edit` cannot clear
    flags, so a preset that holds flags is removed and created again when
    the new setting has none.

    :param RemoveTools tools: The model file work.
    :param str model: The base model id.
    :param RunSetting setting: The flags and context of the run.
    :returns: The scratch id to run the model under.
    :rtype: ModelId
    :raises TuneError: If the model is not registered or `models.yaml`
        cannot be read, edited or written.
    """
    try:
        return write_scratch(tools, model, setting)
    except (ModelEditError, ConfigError, OSError) as error:
        raise TuneError(f"cannot set the scratch preset: {error}") from error


def write_scratch(
    tools: RemoveTools, model: str, setting: RunSetting
) -> ModelId:
    """
    Create, change or recreate the scratch preset.

    :param RemoveTools tools: The model file work.
    :param str model: The base model id.
    :param RunSetting setting: The flags and context of the run.
    :returns: The scratch id.
    :rtype: ModelId
    :raises TuneError: If the model is not registered.
    :raises ModelEditError: If an edit fails.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If the file cannot be read or written.
    """
    specs, _ = tools.edit.parse(tools.edit.read_text())
    base = find_base(specs, model)
    if base is None:
        raise TuneError(f"model '{model}' is not registered")
    options = setting_options(setting, base)
    current = scratch_of(base)
    if current is not None and cannot_clear(current, options):
        run_remove(tools, RemoveRequest(scratch_id(model), RemoveScope()))
        current = None
    request = EditRequest(scratch_id(model), options, current is None)
    run_edit(tools.edit, request)
    return request.model_id


def setting_options(setting: RunSetting, base: ModelSpec) -> EditOptions:
    """
    Turn a run setting into edit options.

    A setting with no context takes the model's own, so a baseline run
    with no flags still has something to write.

    :param RunSetting setting: The flags and context of the run.
    :param ModelSpec base: The registered base model.
    :returns: The options for a preset.
    :rtype: EditOptions
    """
    context = setting.context_length or base.context_length
    return EditOptions(ctx_size=context, flags=setting.flags)


def scratch_of(base: ModelSpec) -> Preset | None:
    """
    Find the scratch preset of a base model.

    :param ModelSpec base: The registered base model.
    :returns: The preset, or None.
    :rtype: Preset | None
    """
    for preset in base.presets:
        if preset.name == SCRATCH_NAME:
            return preset
    return None


def cannot_clear(current: Preset, options: EditOptions) -> bool:
    """
    Tell whether a `set` would leave old flags in the preset.

    :param Preset current: The scratch preset now.
    :param EditOptions options: The options to write.
    :returns: True when the preset holds flags and the options have none.
    :rtype: bool
    """
    return bool(current.flags) and not options.flags
