"""Merge rendered Continue models into an existing `config.yaml` (plan, 79).

A pure function: the existing text, the rendered text and a flag in, the
new text and the names touched out. No I/O. Rewriting the file with PyYAML
drops its comments; the caller backs the file up first.

The file is ordered classes, then functions.
"""

from dataclasses import dataclass
from typing import Any

import yaml

MODELS_KEY = "models"


class InvalidContinueConfig(ValueError):
    """
    The existing file cannot take a merge.
    """


@dataclass(frozen=True, slots=True)
class ContinueMerge:
    """
    The result of a merge.

    :ivar str text: The new file text.
    :ivar tuple[str, ...] added: Names appended.
    :ivar tuple[str, ...] skipped: Names left as they were.
    :ivar tuple[str, ...] replaced: Names swapped for the new item.
    """

    text: str
    added: tuple[str, ...]
    skipped: tuple[str, ...]
    replaced: tuple[str, ...]


def merge_continue_config(
    existing: str, rendered: str, replace: bool
) -> ContinueMerge:
    """
    Merge the rendered models into an existing config.

    :param str existing: The current file text; empty for none.
    :param str rendered: The text from `render_continue_config`; its
        comment header is dropped.
    :param bool replace: Whether a same-name model is replaced; otherwise
        it is skipped.
    :returns: The new text and the names added, skipped and replaced. Keys
        and models that are not replaced stay as they were.
    :rtype: ContinueMerge
    :raises InvalidContinueConfig: If `existing` is not YAML, is not a
        mapping, or has a `models` that is not a list.
    """
    document = load_existing(existing)
    items = existing_items(document)
    incoming = incoming_items(rendered)
    added: list[str] = []
    skipped: list[str] = []
    replaced: list[str] = []
    for item in incoming:
        name = str(item["name"])
        position = find_position(items, name)
        if position is None:
            items.append(item)
            added.append(name)
        elif replace:
            items[position] = item
            replaced.append(name)
        else:
            skipped.append(name)
    document[MODELS_KEY] = items
    return ContinueMerge(
        dump(document), tuple(added), tuple(skipped), tuple(replaced)
    )


def rendered_names(rendered: str) -> tuple[str, ...]:
    """
    Read the model names of a rendered document.

    :param str rendered: The text from `render_continue_config`.
    :returns: The names, in order.
    :rtype: tuple[str, ...]
    """
    return tuple(str(item["name"]) for item in incoming_items(rendered))


def validate_continue_write(
    written: str, original: str, rendered: str
) -> None:
    """
    Check a written file before it replaces the original.

    :param str written: What was read back from the temp file.
    :param str original: The text before the merge; empty for none.
    :param str rendered: The rendered document that was merged.
    :returns: Nothing; a pass means the text is a YAML mapping with every
        rendered model name, and every other key and model equals the
        original (for an empty original, the rendered document's keys).
    :rtype: None
    :raises InvalidContinueConfig: On any of those failing.
    """
    after = load_existing(written)
    before = load_existing(original)
    names = rendered_names(rendered)
    present = [item.get("name") for item in dict_items(after)]
    if not all(name in present for name in names):
        raise InvalidContinueConfig("some Crisol models are missing")
    expected = before or load_existing(rendered)
    if other_keys(after) != other_keys(expected):
        raise InvalidContinueConfig("another key differs from the original")
    if other_models(after, names) != other_models(before, names):
        raise InvalidContinueConfig("another model differs from the original")


def dict_items(document: dict[str, Any]) -> list[dict[str, Any]]:
    """
    List the object items of the `models` of a document.

    :param dict[str, Any] document: The parsed file.
    :returns: The items that are mappings.
    :rtype: list[dict[str, Any]]
    :raises InvalidContinueConfig: If `models` is not a list.
    """
    return [i for i in existing_items(document) if isinstance(i, dict)]


def other_keys(document: dict[str, Any]) -> dict[str, Any]:
    """
    Take every top-level key but `models`.

    :param dict[str, Any] document: The parsed file.
    :returns: The rest of the document.
    :rtype: dict[str, Any]
    """
    return {k: v for k, v in document.items() if k != MODELS_KEY}


def other_models(
    document: dict[str, Any], names: tuple[str, ...]
) -> list[Any]:
    """
    Take the models that are not ours.

    :param dict[str, Any] document: The parsed file.
    :param tuple[str, ...] names: The rendered names.
    :returns: Every item that is not a mapping named in `names`.
    :rtype: list[Any]
    """
    return [
        item
        for item in existing_items(document)
        if not (isinstance(item, dict) and item.get("name") in names)
    ]


def load_existing(existing: str) -> dict[str, Any]:
    """
    Parse the existing file.

    :param str existing: The file text.
    :returns: The top-level mapping; empty for an empty file.
    :rtype: dict[str, Any]
    :raises InvalidContinueConfig: On bad YAML or a non-mapping root.
    """
    try:
        loaded = yaml.safe_load(existing)
    except yaml.YAMLError as error:
        raise InvalidContinueConfig(f"not valid YAML ({error})") from error
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise InvalidContinueConfig("the top level is not a mapping")
    return loaded


def existing_items(document: dict[str, Any]) -> list[Any]:
    """
    Read the `models` list of the existing document.

    :param dict[str, Any] document: The parsed file.
    :returns: A copy of the list; empty when `models` is missing or null.
    :rtype: list[Any]
    :raises InvalidContinueConfig: If `models` is not a list.
    """
    items = document.get(MODELS_KEY)
    if items is None:
        return []
    if not isinstance(items, list):
        raise InvalidContinueConfig("'models' is not a list")
    return list(items)


def incoming_items(rendered: str) -> list[dict[str, Any]]:
    """
    Read the model items of the rendered text.

    :param str rendered: The rendered config.
    :returns: The items, in order.
    :rtype: list[dict[str, Any]]
    """
    return list(yaml.safe_load(rendered)[MODELS_KEY])


def find_position(items: list[Any], name: str) -> int | None:
    """
    Find the item with a name.

    :param list[Any] items: The existing `models` items.
    :param str name: The name to look for.
    :returns: The index of the first item with that `name`, or None.
    :rtype: int | None
    """
    for index, item in enumerate(items):
        if isinstance(item, dict) and item.get("name") == name:
            return index
    return None


def dump(document: dict[str, Any]) -> str:
    """
    Write a document as YAML in the renderer's style.

    :param dict[str, Any] document: The merged document.
    :returns: The text.
    :rtype: str
    """
    return yaml.safe_dump(
        document, sort_keys=False, allow_unicode=True, width=1000
    )
