"""The scratch preset `<model>:tune` (Phase 7, ADR-0035).

`tune run` reaches the server through ONE preset named `tune` on the model
under test. The name is reserved: `named_preset` refuses it. A crash can
leave the preset behind, so the next start looks for leftovers, reports
them and removes them. All edits go through `model_edit` and
`model_remove`; this module only chooses the id and the values.

The file is ordered constants, then functions.
"""

from crisol.application.model_edit import EditTools
from crisol.application.model_remove import (
    RemoveRequest,
    RemoveScope,
    RemoveTools,
    run_remove,
)
from crisol.domain.model_ids import ModelId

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
