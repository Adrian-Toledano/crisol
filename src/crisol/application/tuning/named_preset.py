"""Write the chosen settings as a real preset (Phase 7, ADR-0035).

`tune apply` calls `write_named_preset` once the confirmation passed. It
adds a new preset to the model through `model_edit` and never changes an
existing one. The scratch name is reserved. Like `model add`, it writes
`models.yaml` only; `crisol model apply` loads it into llama-swap.

The file is ordered functions only.
"""

from crisol.application.model_edit import (
    EditReport,
    EditRequest,
    EditTools,
    ModelEditError,
    find_base,
    run_edit,
)
from crisol.application.tuning.scratch_preset import (
    SCRATCH_NAME,
    setting_options,
)
from crisol.application.tuning.tools import TuneError
from crisol.config.settings import ConfigError
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import RunSetting


def write_named_preset(
    edit: EditTools, model: str, name: str, setting: RunSetting
) -> EditReport:
    """
    Add a preset with the chosen flags and context, never overwriting.

    :param EditTools edit: The model file work.
    :param str model: The base model id.
    :param str name: The new preset name; not `tune`.
    :param RunSetting setting: The chosen flags and context.
    :returns: What was written.
    :rtype: EditReport
    :raises TuneError: If the name is reserved, invalid or taken, the
        model is not registered, or `models.yaml` cannot be edited.
    """
    if name == SCRATCH_NAME:
        raise TuneError(f"the preset name '{name}' is reserved for tuning")
    try:
        return add_preset(edit, model, name, setting)
    except ValueError as error:
        raise TuneError(f"invalid preset name: {error}") from error
    except (ModelEditError, ConfigError, OSError) as error:
        raise TuneError(f"cannot write the preset: {error}") from error


def add_preset(
    edit: EditTools, model: str, name: str, setting: RunSetting
) -> EditReport:
    """
    Run the add; `model_edit` refuses an existing preset.

    :param EditTools edit: The model file work.
    :param str model: The base model id.
    :param str name: The preset name.
    :param RunSetting setting: The chosen flags and context.
    :returns: What was written.
    :rtype: EditReport
    :raises TuneError: If the model is not registered.
    :raises ValueError: If the name has a bad character.
    :raises ModelEditError: If the preset exists or the edit fails.
    :raises ConfigError: If `models.yaml` is invalid.
    :raises OSError: If the file cannot be read or written.
    """
    model_id = ModelId(model, name)
    specs, _ = edit.parse(edit.read_text())
    base = find_base(specs, model)
    if base is None:
        raise TuneError(f"model '{model}' is not registered")
    options = setting_options(setting, base)
    return run_edit(edit, EditRequest(model_id, options, True))
