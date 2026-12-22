"""One rule for whole numbers read from JSON and YAML."""

from typing import TypeGuard


def is_count(value: object) -> TypeGuard[int]:
    """
    Tell whether a decoded value is a whole number (a bool is not one).

    :param object value: Any value decoded from JSON or YAML.
    :returns: True for an int that is not a bool; type checkers then see
        an `int`.
    :rtype: TypeGuard[int]
    """
    return isinstance(value, int) and not isinstance(value, bool)
