"""Merge a rendered Copilot group into VS Code's `chatLanguageModels.json`.

Pure functions: the existing text, the rendered text and a flag in, the new
text and the names touched out; plus a check of a written text. No I/O. The
file is strict JSON (an array of provider groups); a file that is not is
refused so the caller leaves it alone.

The file is ordered constants, classes, then functions.
"""

import json
from dataclasses import dataclass
from typing import Any

GROUP_NAME = "Crisol"
VENDOR = "customendpoint"
MODELS_KEY = "models"
ID_KEY = "id"
NAME_KEY = "name"


class InvalidCopilotConfig(ValueError):
    """
    The existing or written file is not usable.
    """


@dataclass(frozen=True, slots=True)
class CopilotMerge:
    """
    The result of a merge.

    :ivar str text: The new file text.
    :ivar tuple[str, ...] added: Names of models appended.
    :ivar tuple[str, ...] skipped: Names of models left as they were.
    :ivar tuple[str, ...] replaced: Names of models swapped for the new one.
    :ivar int dropped: Placeholder models (empty id) removed.
    :ivar bool changed: Whether the new document differs from the old one.
    """

    text: str
    added: tuple[str, ...]
    skipped: tuple[str, ...]
    replaced: tuple[str, ...]
    dropped: int
    changed: bool


@dataclass(slots=True)
class ModelTally:
    """
    The names touched while merging the models of one group.

    :ivar list[str] added: Names appended.
    :ivar list[str] skipped: Names left as they were.
    :ivar list[str] replaced: Names swapped.
    :ivar int dropped: Placeholders removed.
    """

    added: list[str]
    skipped: list[str]
    replaced: list[str]
    dropped: int


def merge_copilot_config(
    existing_text: str, rendered_group: str, replace: bool
) -> CopilotMerge:
    """
    Merge the rendered group into an existing file.

    :param str existing_text: The current file text.
    :param str rendered_group: The text from `render_copilot_config` (an
        array with one group).
    :param bool replace: Whether a same-id model is replaced; otherwise it
        is skipped.
    :returns: The new text (tab-indented) and the names added, skipped and
        replaced, the placeholders dropped and whether anything changed.
        Groups other than ours stay equal; our group keeps its other
        fields; its placeholder models (empty id) are dropped.
    :rtype: CopilotMerge
    :raises InvalidCopilotConfig: If `existing_text` is not strict JSON, is
        not an array of objects, or our group has a `models` that is not a
        list.
    """
    original = load_array(existing_text)
    incoming = incoming_group(rendered_group)
    document = list(original)
    position = find_group(document)
    tally = ModelTally([], [], [], 0)
    if position is None:
        document.append(incoming)
        tally.added = [str(m[NAME_KEY]) for m in incoming[MODELS_KEY]]
    else:
        document[position] = merged_group(
            document[position], incoming, replace, tally
        )
    return CopilotMerge(
        dump(document),
        tuple(tally.added),
        tuple(tally.skipped),
        tuple(tally.replaced),
        tally.dropped,
        document != original,
    )


def validate_copilot_write(
    written_text: str, original_text: str, rendered_group: str
) -> None:
    """
    Check a written file before it replaces the original.

    :param str written_text: What was read back from the temp file.
    :param str original_text: The text of the file before the merge.
    :param str rendered_group: The rendered group that was merged.
    :returns: Nothing; a pass means the text is a strict JSON array, holds
        our group with every rendered model id, and every other group
        equals the original.
    :rtype: None
    :raises InvalidCopilotConfig: On any of those failing.
    """
    written = load_array(written_text)
    original = load_array(original_text)
    incoming = incoming_group(rendered_group)
    ours = find_group(written)
    if ours is None:
        raise InvalidCopilotConfig("the Crisol group is missing")
    wanted = [m[ID_KEY] for m in incoming[MODELS_KEY]]
    present = written_ids(written[ours])
    if not all(model_id in present for model_id in wanted):
        raise InvalidCopilotConfig("some Crisol models are missing")
    if others(written) != others(original):
        raise InvalidCopilotConfig("another group differs from the original")


def written_ids(group: dict[str, Any]) -> list[Any]:
    """
    List the ids of the object models of a group.

    :param dict[str, Any] group: The group.
    :returns: The `id` of each object item, in order.
    :rtype: list[Any]
    """
    models = group.get(MODELS_KEY, [])
    return [m.get(ID_KEY) for m in models if isinstance(m, dict)]


def load_array(text: str) -> list[dict[str, Any]]:
    """
    Parse strict JSON that must be an array of objects.

    :param str text: The file text.
    :returns: The groups.
    :rtype: list[dict[str, Any]]
    :raises InvalidCopilotConfig: On bad JSON (comments, trailing commas,
        NaN), a non-array root or an item that is not an object.
    """
    try:
        loaded = json.loads(text, parse_constant=reject_constant)
    except ValueError as error:
        raise InvalidCopilotConfig(f"not strict JSON ({error})") from error
    if not isinstance(loaded, list):
        raise InvalidCopilotConfig("the top level is not an array")
    if not all(isinstance(item, dict) for item in loaded):
        raise InvalidCopilotConfig("an item of the array is not an object")
    return loaded


def reject_constant(name: str) -> None:
    """
    Refuse the NaN and Infinity constants Python's parser accepts.

    :param str name: The constant.
    :returns: Never.
    :rtype: None
    :raises ValueError: Always.
    """
    raise ValueError(f"{name} is not valid JSON")


def incoming_group(rendered_group: str) -> dict[str, Any]:
    """
    Read the group of the rendered text.

    :param str rendered_group: The rendered array.
    :returns: Its first group.
    :rtype: dict[str, Any]
    """
    return dict(json.loads(rendered_group)[0])


def find_group(document: list[dict[str, Any]]) -> int | None:
    """
    Find our group.

    :param list[dict[str, Any]] document: The groups.
    :returns: The index of the first customendpoint group named Crisol, or
        None.
    :rtype: int | None
    """
    for index, group in enumerate(document):
        if group.get("vendor") == VENDOR and group.get(NAME_KEY) == GROUP_NAME:
            return index
    return None


def merged_group(
    group: dict[str, Any],
    incoming: dict[str, Any],
    replace: bool,
    tally: ModelTally,
) -> dict[str, Any]:
    """
    Merge the incoming models into our existing group.

    :param dict[str, Any] group: The existing group.
    :param dict[str, Any] incoming: The rendered group.
    :param bool replace: Whether same-id models are replaced.
    :param ModelTally tally: Filled with the names touched.
    :returns: A copy of the group with the merged `models`.
    :rtype: dict[str, Any]
    :raises InvalidCopilotConfig: If `models` is not a list.
    """
    models = existing_models(group)
    kept = [m for m in models if not is_placeholder(m)]
    tally.dropped = len(models) - len(kept)
    for item in incoming[MODELS_KEY]:
        merge_model(kept, item, replace, tally)
    return {**group, MODELS_KEY: kept}


def existing_models(group: dict[str, Any]) -> list[Any]:
    """
    Read the `models` of a group.

    :param dict[str, Any] group: The group.
    :returns: A copy of the list; empty when missing.
    :rtype: list[Any]
    :raises InvalidCopilotConfig: If `models` is not a list.
    """
    models = group.get(MODELS_KEY, [])
    if not isinstance(models, list):
        raise InvalidCopilotConfig(
            "'models' of the Crisol group is not a list"
        )
    return list(models)


def is_placeholder(model: Any) -> bool:
    """
    Tell if a model is the empty one VS Code adds for a new group.

    :param Any model: An item of `models`.
    :returns: True when it is an object whose `id` is the empty string.
    :rtype: bool
    """
    return isinstance(model, dict) and model.get(ID_KEY) == ""


def merge_model(
    models: list[Any], item: dict[str, Any], replace: bool, tally: ModelTally
) -> None:
    """
    Add, replace or skip one incoming model, by id.

    :param list[Any] models: The group's models; changed in place.
    :param dict[str, Any] item: The incoming model.
    :param bool replace: Whether a same-id model is replaced.
    :param ModelTally tally: Receives the name.
    :returns: Nothing.
    :rtype: None
    """
    name = str(item[NAME_KEY])
    position = find_model(models, item[ID_KEY])
    if position is None:
        models.append(item)
        tally.added.append(name)
    elif replace:
        models[position] = item
        tally.replaced.append(name)
    else:
        tally.skipped.append(name)


def find_model(models: list[Any], model_id: str) -> int | None:
    """
    Find the model with an id.

    :param list[Any] models: The existing models.
    :param str model_id: The id.
    :returns: The index of the first one with that id, or None.
    :rtype: int | None
    """
    for index, model in enumerate(models):
        if isinstance(model, dict) and model.get(ID_KEY) == model_id:
            return index
    return None


def others(document: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    List the groups that are not ours.

    :param list[dict[str, Any]] document: The groups.
    :returns: Every group but the first customendpoint one named Crisol.
    :rtype: list[dict[str, Any]]
    """
    ours = find_group(document)
    return [g for index, g in enumerate(document) if index != ours]


def dump(document: list[dict[str, Any]]) -> str:
    """
    Write the groups as VS Code does.

    :param list[dict[str, Any]] document: The merged groups.
    :returns: Tab-indented JSON ending in a newline.
    :rtype: str
    """
    return json.dumps(document, indent="\t", ensure_ascii=False) + "\n"
