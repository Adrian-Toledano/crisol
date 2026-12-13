"""ModelConfigSource that reads a llama-swap `llama-swap.yaml`.

Semantics, as read from the llama-swap v280 source
(`internal/config/load.go`, `docs/config.example.yaml`), not from a live
server:

- Top-level `globalTTL` is the default idle time in seconds. It defaults to
  0 and must not be negative.
- Each model's `ttl` defaults to -1, which means "use globalTTL". A `ttl`
  of 0 means never unload. A `ttl` below -1 is invalid.
- `models` maps each model id to its settings.

- Top-level `macros` maps a name to text. `${name}` in a model's `cmd` is
  replaced by that text. Macros are expanded in file order, so a macro may
  use an earlier one. A `${name}` that is not a macro (llama-swap reserves
  `${PORT}`, for one) is left as written: it is not an error here.

A file with no models is an error: the doctor would otherwise report a
healthy policy for an engine that serves nothing.

Raw yaml and OS errors never leave this module.

The file is ordered constants, classes, then functions.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from crisol.domain.errors import ModelConfigError
from crisol.domain.models import ConfiguredModel

INHERIT_TTL = -1


class LlamaSwapConfigReader:
    """
    A `ModelConfigSource` backed by a llama-swap YAML file.

    The file is read on every `models()` call, never on construction, so
    the reader can be built before the file exists.
    """

    def __init__(self, path: Path) -> None:
        """
        Build the reader.

        :param Path path: The `llama-swap.yaml` file to read.
        :returns: Nothing.
        :rtype: None
        """
        self._path = path

    def models(self) -> list[ConfiguredModel]:
        """
        Read the models and work out each effective ttl.

        :returns: The models in file order.
        :rtype: list[ConfiguredModel]
        :raises ModelConfigError: If the file is missing, is not valid
            YAML or llama-swap config, or defines no models.
        """
        document = load_document(self._path)
        global_ttl = read_seconds(self._path, document, "globalTTL", 0)
        entries = read_entries(self._path, document)
        macros = read_macros(self._path, document)
        return [
            build_model(self._path, name, entry, global_ttl, macros)
            for name, entry in entries.items()
        ]


def load_document(path: Path) -> dict[str, Any]:
    """
    Read the YAML file as a mapping.

    :param Path path: The file.
    :returns: The top-level mapping. Empty for an empty file.
    :rtype: dict[str, Any]
    :raises ModelConfigError: If it cannot be read, is not YAML, or is not
        a mapping.
    """
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ModelConfigError(f"{path}: cannot read: {error}") from error
    except yaml.YAMLError as error:
        raise ModelConfigError(f"{path}: invalid YAML: {error}") from error
    if document is None:
        return {}
    if not isinstance(document, dict):
        raise ModelConfigError(f"{path}: expected a mapping at the top")
    return document


def read_entries(path: Path, document: dict[str, Any]) -> dict[Any, Any]:
    """
    Take the `models` mapping out of the document.

    :param Path path: The file, for messages.
    :param dict[str, Any] document: The top-level mapping.
    :returns: The model id to settings mapping, not empty.
    :rtype: dict[Any, Any]
    :raises ModelConfigError: If `models` is missing, empty or not a
        mapping.
    """
    entries = document.get("models")
    if entries is None or entries == {}:
        raise ModelConfigError(f"{path}: the file defines no models")
    if not isinstance(entries, dict):
        raise ModelConfigError(f"{path}: 'models' must be a mapping")
    return entries


def read_macros(path: Path, document: dict[str, Any]) -> dict[str, str]:
    """
    Take the `macros` mapping out of the document, expanded in file order.

    :param Path path: The file, for messages.
    :param dict[str, Any] document: The top-level mapping.
    :returns: The macro name to its text, with earlier macros already
        expanded inside later ones. Empty when there are none.
    :rtype: dict[str, str]
    :raises ModelConfigError: If `macros` is not a mapping of text.
    """
    raw = document.get("macros")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ModelConfigError(f"{path}: 'macros' must be a mapping")
    macros: dict[str, str] = {}
    for name, text in raw.items():
        if not isinstance(text, str):
            raise ModelConfigError(f"{path}: macro '{name}' must be text")
        macros[str(name)] = expand_macros(text, macros).strip()
    return macros


def expand_macros(text: str, macros: dict[str, str]) -> str:
    """
    Replace each `${name}` that names a macro with the macro's text.

    :param str text: The text to expand.
    :param dict[str, str] macros: The macros known so far.
    :returns: The text, with unknown placeholders left as written.
    :rtype: str
    """
    for name, value in macros.items():
        text = text.replace("${" + name + "}", value)
    return text


def read_cmd(
    path: Path, name: str, entry: dict[str, Any], macros: dict[str, str]
) -> str | None:
    """
    Read a model's launch command and expand the macros in it.

    :param Path path: The file, for messages.
    :param str name: The model id, for messages.
    :param dict[str, Any] entry: The model's settings.
    :param dict[str, str] macros: The expanded macros.
    :returns: The stripped, expanded command, or None when there is none.
    :rtype: str | None
    :raises ModelConfigError: If `cmd` is not text or is blank.
    """
    cmd = entry.get("cmd")
    if cmd is None:
        return None
    if not isinstance(cmd, str) or not cmd.strip():
        raise ModelConfigError(
            f"{path}: model '{name}': cmd must be non-blank text"
        )
    return expand_macros(cmd, macros).strip()


def build_model(
    path: Path,
    name: Any,
    entry: Any,
    global_ttl: int,
    macros: dict[str, str],
) -> ConfiguredModel:
    """
    Build one model with its effective ttl.

    :param Path path: The file, for messages.
    :param Any name: The key of the model in `models`.
    :param Any entry: The model's settings.
    :param int global_ttl: The validated `globalTTL`, in seconds.
    :param dict[str, str] macros: The expanded macros.
    :returns: The model.
    :rtype: ConfiguredModel
    :raises ModelConfigError: If the id, the settings, the cmd or the ttl
        is invalid (including a ttl too large for a duration).
    """
    if not isinstance(name, str) or not name.strip():
        raise ModelConfigError(f"{path}: invalid model id in 'models'")
    if not isinstance(entry, dict):
        raise ModelConfigError(f"{path}: model '{name}' must be a mapping")
    own_ttl = read_seconds(path, entry, "ttl", INHERIT_TTL, f"model '{name}'")
    if own_ttl < INHERIT_TTL:
        raise ModelConfigError(f"{path}: model '{name}': ttl below -1")
    seconds = global_ttl if own_ttl == INHERIT_TTL else own_ttl
    try:
        ttl = to_ttl(seconds)
    except OverflowError as error:
        raise ModelConfigError(
            f"{path}: model '{name}': ttl is too large"
        ) from error
    return ConfiguredModel(name, ttl, read_cmd(path, name, entry, macros))


def read_seconds(
    path: Path,
    mapping: dict[str, Any],
    key: str,
    default: int,
    owner: str = "the file",
) -> int:
    """
    Read an integer number of seconds, such as `ttl` or `globalTTL`.

    :param Path path: The file, for messages.
    :param dict[str, Any] mapping: Where to look for `key`.
    :param str key: The key to read.
    :param int default: The value when the key is absent.
    :param str owner: What the mapping belongs to, for messages.
    :returns: The integer value, or `default`.
    :rtype: int
    :raises ModelConfigError: If the value is not an integer (a bool is
        not), or if it is `globalTTL` and negative.
    """
    value = mapping.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ModelConfigError(f"{path}: {owner}: {key} must be an integer")
    if key == "globalTTL" and value < 0:
        raise ModelConfigError(f"{path}: globalTTL must not be negative")
    return value


def to_ttl(seconds: int) -> timedelta | None:
    """
    Turn an effective ttl in seconds into the domain value.

    :param int seconds: The effective ttl. 0 means never unload.
    :returns: None for never, else the duration.
    :rtype: timedelta | None
    """
    never_unloads = 0
    if seconds == never_unloads:
        return None
    return timedelta(seconds=seconds)
