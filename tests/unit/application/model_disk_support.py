"""Helper shared by the model edit and remove tests.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from typing import Protocol


class ModelsDisk(Protocol):
    """
    The part of a pretend disk that `models_writer` touches.

    :ivar str models: The models file text.
    :ivar list[str] events: The order of the writes.
    """

    models: str
    events: list[str]


def models_writer(disk: ModelsDisk) -> Callable[[str], None]:
    """
    Build the `write_models` tool of a pretend disk.

    :param ModelsDisk disk: The disk to write to.
    :returns: A function that stores the text and records a "models" event.
    :rtype: Callable[[str], None]
    """

    def write_models(text: str) -> None:
        disk.models = text
        disk.events.append("models")

    return write_models
