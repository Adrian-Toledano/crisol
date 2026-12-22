"""Model id grammar: `<base>` or `<base>:<preset>` (ADR-0027)."""

import re
from dataclasses import dataclass

ID_SEPARATOR = ":"
PART_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
CANONICAL_BASE_PATTERN = re.compile(
    r"[a-z0-9.]+"
    r"-\d+(?:\.\d+)?b(?:-a\d+(?:\.\d+)?b)?"
    r"-[a-z0-9]+(?:_[a-z0-9]+)*"
)


@dataclass(frozen=True, slots=True)
class ModelId:
    """
    A model id, optionally naming a preset of a base model.

    The text form is `<base>` or `<base>:<preset>`. Parsing is lenient:
    any base made of the allowed characters is accepted, so ids such as
    `code-moe` still parse. `is_canonical` is the strict check that new ids
    must pass.

    Allowed characters in both parts: ASCII letters, digits, `.`, `_` and
    `-`. The only separator is one `:`; no part is empty; `@` and `/` are
    rejected.

    A base is canonical when it is `<family>-<size>-<quant>` in lowercase:

    - family: one or more of `a-z`, `0-9` and `.` (no hyphen, so
      `qwen3.5` is a family and `qwen-coder` is not);
    - size: a number with an optional decimal part and a `b`, optionally
      followed by `-a<number>b` for the active parameters of a MoE
      (`8b`, `1.7b`, `30b-a3b`);
    - quant: lowercase letters and digits, groups joined by `_`
      (`q4_k_m`, `q8_0`, `iq4_xs`, `bf16`).

    The preset is never checked for shape.

    :ivar str base: The base model id. Allowed characters only, not empty.
    :ivar str | None preset: The preset name, or None for the base model.
        Allowed characters only, not empty when given.
    """

    base: str
    preset: str | None = None

    def __post_init__(self) -> None:
        """
        Validate the parts.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a part is empty or has a character outside
            the allowed set. The message names the part.
        """
        _check_part("base", self.base)
        if self.preset is not None:
            _check_part("preset", self.preset)

    @classmethod
    def parse(cls, text: str) -> "ModelId":
        """
        Parse an id text, leniently about the base shape.

        :param str text: `<base>` or `<base>:<preset>`.
        :returns: The parsed id.
        :rtype: ModelId
        :raises ValueError: If the text is not a valid model id. The
            message starts with "model id".
        """
        base, separator, preset = text.partition(ID_SEPARATOR)
        try:
            return cls(base, preset if separator else None)
        except ValueError as error:
            raise ValueError(f"model id {text!r}: {error}") from error

    def is_canonical(self) -> bool:
        """
        Tell whether the base has the `<family>-<size>-<quant>` shape.

        :returns: True when the base is canonical (see the class docs).
        :rtype: bool
        """
        return CANONICAL_BASE_PATTERN.fullmatch(self.base) is not None

    def __str__(self) -> str:
        """
        Format the id as `<base>` or `<base>:<preset>`.

        :returns: The id text.
        :rtype: str
        """
        if self.preset is None:
            return self.base
        return join_id(self.base, self.preset)


def join_id(base: str, preset: str) -> str:
    """
    Join a base id and a preset name into `<base>:<preset>`.

    :param str base: The base id.
    :param str preset: The preset name.
    :returns: The full id text.
    :rtype: str
    """
    return f"{base}{ID_SEPARATOR}{preset}"


def split_id(text: str) -> tuple[str, str]:
    """
    Split an id text into its base and its preset.

    :param str text: `<base>` or `<base>:<preset>`.
    :returns: The base and the preset (empty for a bare base).
    :rtype: tuple[str, str]
    """
    base, _, preset = text.partition(ID_SEPARATOR)
    return base, preset


def full_id(base: str, preset: str) -> str:
    """
    Join a base and a preset that may be empty.

    :param str base: The base id.
    :param str preset: The preset name, empty for a base model.
    :returns: `<base>`, or `<base>:<preset>`.
    :rtype: str
    """
    return join_id(base, preset) if preset else base


def base_of(text: str) -> str:
    """
    Take the base part of an id text.

    :param str text: `<base>` or `<base>:<preset>`.
    :returns: The text before the first separator, or the whole text.
    :rtype: str
    """
    return text.partition(ID_SEPARATOR)[0]


def _check_part(name: str, value: str) -> None:
    """
    Check one part of an id.

    :param str name: The part name, for the message.
    :param str value: The part text.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: If the part is empty or has a disallowed character.
    """
    if PART_PATTERN.fullmatch(value) is None:
        raise ValueError(
            f"{name} must be non-empty and use only A-Z a-z 0-9 . _ -"
        )
