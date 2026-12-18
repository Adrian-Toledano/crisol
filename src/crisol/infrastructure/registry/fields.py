"""Parsers for the optional fields of `config/models.yaml`.

Each parser takes the raw YAML value and a `where` text (the file and entry,
for messages) and returns a domain value or raises `ConfigError`.

The file is ordered constants, then functions.
"""

from pathlib import PurePosixPath
from typing import Any

from crisol.config.settings import ConfigError
from crisol.domain.model_files import ModelSource
from crisol.domain.model_ids import ModelId
from crisol.domain.models import Preset, SharedSettings

CONTEXT_FLAGS = ("--ctx-size", "-c")
SOURCE_KEYS = frozenset({"repo", "file", "revision"})
PRESET_KEYS = frozenset({"flags", "context_length", "ttl"})
SHARED_KEYS = frozenset({"base", "health_check_timeout", "ttl"})


def check_keys(
    where: str, raw: dict[Any, Any], allowed: frozenset[str]
) -> None:
    """
    Reject any key that is not allowed.

    :param str where: The file and place, for messages.
    :param dict[Any, Any] raw: The mapping to check.
    :param frozenset[str] allowed: The keys that may appear.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: At the first unknown key, naming it.
    """
    for key in raw:
        if key not in allowed:
            known = ", ".join(sorted(allowed))
            raise ConfigError(
                f"{where}: unknown key '{key}' (expected one of {known})"
            )


def parse_int(where: str, name: str, raw: Any) -> int | None:
    """
    Check an optional integer value.

    :param str where: The file and place, for messages.
    :param str name: The key, for messages.
    :param Any raw: The value, or None when absent.
    :returns: The number, or None.
    :rtype: int | None
    :raises ConfigError: If it is present and not an integer.
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigError(f"{where}: {name} must be int")
    return raw


def parse_file(where: str, raw: Any) -> str | None:
    """
    Check the GGUF file name, a relative path under the models directory.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `file`, or None when absent.
    :returns: The name, or None.
    :rtype: str | None
    :raises ConfigError: If it is not text, or is absolute or climbs out
        with `..`.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ConfigError(f"{where}: file must be text")
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts:
        raise ConfigError(f"{where}: file must be a name under the models dir")
    return raw


def parse_source(where: str, raw: Any) -> ModelSource | None:
    """
    Turn the raw `source` mapping into a `ModelSource`.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `source`, or None when absent.
    :returns: The source, or None.
    :rtype: ModelSource | None
    :raises ConfigError: If it is malformed or has unknown keys.
    """
    if raw is None:
        return None
    here = f"{where}: source"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: source must be a mapping")
    check_keys(here, raw, SOURCE_KEYS)
    for key in ("repo", "file"):
        if not isinstance(raw.get(key), str):
            raise ConfigError(f"{here}: {key} must be text")
    revision = raw.get("revision", "main")
    if not isinstance(revision, str):
        raise ConfigError(f"{here}: revision must be text")
    try:
        return ModelSource(raw["repo"], raw["file"], revision)
    except ValueError as error:
        raise ConfigError(f"{here}: {error}") from error


def parse_flags(where: str, raw: Any) -> tuple[str, ...]:
    """
    Check a list of raw llama-server flags.

    :param str where: The file and place, for messages.
    :param Any raw: The value of `flags`, or None when absent.
    :returns: The flags as written, empty when absent.
    :rtype: tuple[str, ...]
    :raises ConfigError: If it is not a list of non-blank text, or sets the
        context size, which `context_length` owns.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(f, str) for f in raw):
        raise ConfigError(f"{where}: flags must be a list of text")
    if any(not flag.strip() for flag in raw):
        raise ConfigError(f"{where}: flags must not hold a blank item")
    if any(flag in CONTEXT_FLAGS for flag in raw):
        raise ConfigError(
            f"{where}: flags: use context_length, not --ctx-size"
        )
    return tuple(raw)


def parse_presets(where: str, base_id: str, raw: Any) -> tuple[Preset, ...]:
    """
    Turn the raw `presets` mapping into presets, in file order.

    :param str where: The file and entry, for messages.
    :param str base_id: The model's runtime id, to check the id grammar.
    :param Any raw: The value of `presets`, or None when absent.
    :returns: The presets, empty when absent.
    :rtype: tuple[Preset, ...]
    :raises ConfigError: If it is not a mapping or a preset is invalid.
    """
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: presets must be a mapping")
    return tuple(
        parse_preset(f"{where}: preset '{name}'", base_id, name, body)
        for name, body in raw.items()
    )


def parse_preset(where: str, base_id: str, name: Any, raw: Any) -> Preset:
    """
    Build one preset from its name and raw body.

    :param str where: The file, entry and preset, for messages.
    :param str base_id: The model's runtime id.
    :param Any name: The preset name, a key of `presets`.
    :param Any raw: The body: a mapping, or None for an empty one.
    :returns: The preset.
    :rtype: Preset
    :raises ConfigError: If the name or the body is invalid.
    """
    body = {} if raw is None else raw
    if not isinstance(body, dict):
        raise ConfigError(f"{where}: must be a mapping")
    check_keys(where, body, PRESET_KEYS)
    check_name(where, base_id, name)
    context = parse_int(where, "context_length", body.get("context_length"))
    flags = parse_flags(where, body.get("flags"))
    ttl = parse_int(where, "ttl", body.get("ttl"))
    try:
        return Preset(name, flags, context, ttl)
    except ValueError as error:
        raise ConfigError(f"{where}: {error}") from error


def check_name(where: str, base_id: str, name: Any) -> None:
    """
    Check that `<base_id>:<name>` is a valid model id.

    :param str where: The file, entry and preset, for messages.
    :param str base_id: The model's runtime id.
    :param Any name: The preset name.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If the name is not text or breaks the id grammar.
    """
    if not isinstance(name, str):
        raise ConfigError(f"{where}: name must be text")
    try:
        ModelId.parse(f"{base_id}:{name}")
    except ValueError as error:
        raise ConfigError(
            f"{where}: name is not a valid id part: {error}"
        ) from error


def parse_shared(where: str, raw: Any) -> SharedSettings:
    """
    Turn the raw top-level `shared` mapping into `SharedSettings`.

    :param str where: The file, for messages.
    :param Any raw: The value of `shared`, or None when absent.
    :returns: The settings; all None when absent.
    :rtype: SharedSettings
    :raises ConfigError: If it is malformed, has unknown keys or a bad
        value.
    """
    if raw is None:
        return SharedSettings()
    here = f"{where}: shared"
    if not isinstance(raw, dict):
        raise ConfigError(f"{here} must be a mapping")
    check_keys(here, raw, SHARED_KEYS)
    base = raw.get("base")
    if base is not None and not isinstance(base, str):
        raise ConfigError(f"{here}: base must be text")
    timeout = parse_int(
        here, "health_check_timeout", raw.get("health_check_timeout")
    )
    ttl = parse_int(here, "ttl", raw.get("ttl"))
    try:
        return SharedSettings(base, timeout, ttl)
    except ValueError as error:
        raise ConfigError(f"{here}: {error}") from error
