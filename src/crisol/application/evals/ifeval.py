"""Load the shipped IFEval subset as eval items."""

import json
from pathlib import Path

from crisol.domain.evals import (
    AnswerValue,
    EvalItem,
    EvalSuite,
    ExpectedInstruction,
)


def load_ifeval_items(path: Path) -> tuple[EvalItem, ...]:
    """
    Read an IFEval JSONL file into eval items.

    Each line has the fields of the source file: `key`, `prompt`,
    `instruction_id_list` and `kwargs`.

    :param Path path: The JSONL file.
    :returns: One item per non-empty line, in file order.
    :rtype: tuple[EvalItem, ...]
    :raises ValueError: If a line is not valid or an item is invalid.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(_item_from_line(line) for line in lines if line.strip())


def _item_from_line(line: str) -> EvalItem:
    """
    Build one item from one JSON line.

    :param str line: A JSON object.
    :returns: The item, with id `ifeval-<key>`.
    :rtype: EvalItem
    :raises ValueError: If the JSON or the item is invalid.
    """
    row = json.loads(line)
    ids = row["instruction_id_list"]
    kwargs = row["kwargs"]
    if len(ids) != len(kwargs):
        raise ValueError(f"key {row['key']}: ids and kwargs differ in size")
    instructions = tuple(
        ExpectedInstruction(name, _pairs(arguments))
        for name, arguments in zip(ids, kwargs, strict=True)
    )
    return EvalItem(
        item_id=f"ifeval-{row['key']}",
        suite=EvalSuite.IFEVAL,
        prompt=row["prompt"],
        instructions=instructions,
    )


def _pairs(
    arguments: dict[str, object],
) -> tuple[tuple[str, AnswerValue], ...]:
    """
    Turn an argument mapping into (name, value) pairs.

    :param dict[str, object] arguments: The source arguments.
    :returns: The pairs, in source order.
    :rtype: tuple[tuple[str, AnswerValue], ...]
    """
    return tuple((name, _value(value)) for name, value in arguments.items())


def _value(value: object) -> AnswerValue:
    """
    Convert a JSON value, lists becoming tuples.

    :param object value: A JSON value.
    :returns: The value as an `AnswerValue`.
    :rtype: AnswerValue
    :raises ValueError: If the value has an unsupported type.
    """
    if isinstance(value, list):
        return tuple(_value(item) for item in value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    raise ValueError(f"unsupported argument value: {value!r}")
