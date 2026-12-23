"""Parsers for the optional fields of `config/models.yaml`.

Each parser takes the raw YAML value and a `where` text (the file and entry,
for messages) and returns a domain value or raises `ConfigError`.

The file is ordered constants, then functions.
"""

import re
import shlex
from enum import StrEnum
from typing import Any

from crisol.domain.context_size import CONTEXT_FLAGS
from crisol.domain.errors import ConfigError
from crisol.domain.model_files import (
    PROVIDER_BRANCH,
    PROVIDERS,
    Mirror,
    ModelSource,
)
from crisol.domain.model_ids import ModelId, join_id
from crisol.domain.models import (
    DEFAULT_EDITOR_ROLES,
    EditorRole,
    ModelCapability,
    Preset,
    SharedSettings,
)
from crisol.infrastructure.whole_number import is_count

MODEL_FLAGS = ("--model", "-m")
# A short flag with its value glued on: `-c5`, `-m5`, `-m./a.gguf`.
ATTACHED_VALUE = re.compile(r"-[cm][0-9./]")
FILE_PATTERN = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
SOURCE_KEYS = frozenset({"repo", "file", "revision", "sha256", "mirrors"})
MIRROR_KEYS = frozenset({"repo", "revision"})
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
    if not is_count(raw):
        raise ConfigError(f"{where}: {name} must be int")
    return raw


def parse_file(where: str, raw: Any) -> str | None:
    """
    Check the GGUF file name, a relative path under the models directory.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `file`, or None when absent.
    :returns: The name, or None.
    :rtype: str | None
    :raises ConfigError: If it is not text, or is not made of plain
        segments (letters, digits, `.`, `_`, `-`) joined by `/`: no
        leading `-`, `.` or `..` segment, absolute path, space, newline
        or quote.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ConfigError(f"{where}: file must be text")
    if not is_plain_path(raw):
        raise ConfigError(f"{where}: file must be a name under the models dir")
    return raw


def is_plain_path(text: str) -> bool:
    """
    Tell whether a file name is safe to put in a launch command.

    :param str text: The file name.
    :returns: True for plain relative segments that cannot add a flag or
        leave the models directory.
    :rtype: bool
    """
    if not FILE_PATTERN.fullmatch(text) or text.startswith("-"):
        return False
    return not any(part in (".", "..") for part in text.split("/"))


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
    sha256 = raw.get("sha256")
    if sha256 is not None and not isinstance(sha256, str):
        not_text = (
            "sha256 must be quoted text of 64 lowercase hex characters, "
            'e.g. sha256: "abc..."'
        )
        raise ConfigError(f"{here}: {not_text}")
    mirrors = parse_mirrors(here, raw.get("mirrors"))
    try:
        return ModelSource(raw["repo"], raw["file"], revision, sha256, mirrors)
    except ValueError as error:
        raise ConfigError(f"{here}: {error}") from error


def parse_mirrors(where: str, raw: Any) -> tuple[Mirror, ...]:
    """
    Turn the raw `mirrors` mapping of a source into mirrors.

    :param str where: The file, entry and `source`, for messages.
    :param Any raw: The value of `mirrors`, or None when absent.
    :returns: One mirror per provider, in file order; empty when absent.
    :rtype: tuple[Mirror, ...]
    :raises ConfigError: If it is malformed, names an unknown provider or
        a mirror has an unknown key, a non-text repo or a bad value.
    """
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: mirrors must be a mapping")
    return tuple(parse_mirror(where, name, body) for name, body in raw.items())


def parse_mirror(where: str, provider: Any, raw: Any) -> Mirror:
    """
    Turn one entry of `mirrors` into a `Mirror`.

    :param str where: The file, entry and `source`, for messages.
    :param Any provider: The key, a provider name.
    :param Any raw: The mapping `{repo, revision}`.
    :returns: The mirror; the revision defaults to the provider's branch.
    :rtype: Mirror
    :raises ConfigError: If the provider is unknown, the body is not a
        mapping with a text `repo`, or a value is invalid.
    """
    if provider not in PROVIDERS:
        known = ", ".join(PROVIDERS)
        raise ConfigError(
            f"{where}: unknown provider {provider!r} (expected {known})"
        )
    here = f"{where}: mirrors.{provider}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{here} must be a mapping")
    check_keys(here, raw, MIRROR_KEYS)
    repo = raw.get("repo")
    revision = raw.get("revision", PROVIDER_BRANCH[provider])
    if not isinstance(repo, str):
        raise ConfigError(f"{here}: repo must be text")
    if not isinstance(revision, str):
        raise ConfigError(f"{here}: revision must be text")
    try:
        return Mirror(provider, repo, revision)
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
        context size or the model file, which `context_length` and `file`
        own.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(f, str) for f in raw):
        raise ConfigError(f"{where}: flags must be a list of text")
    if any(not flag.strip() for flag in raw):
        raise ConfigError(f"{where}: flags must not hold a blank item")
    for flag in raw:
        check_owned_flag(where, flag)
    return tuple(raw)


def check_owned_flag(where: str, flag: str) -> None:
    """
    Reject a flag item that sets what the generator writes itself.

    The item is split like a shell would; every word, or the part before
    its `=`, is compared with the owned flags, and a short flag with its
    value attached (`-c5`) is rejected too.

    :param str where: The file and place, for messages.
    :param str flag: One item of `flags`.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If the item sets the context size or the model
        file, or cannot be split.
    """
    try:
        words = shlex.split(flag)
    except ValueError as error:
        raise ConfigError(f"{where}: flags: cannot split '{flag}'") from error
    for word in words:
        check_owned_word(where, word)


def check_owned_word(where: str, word: str) -> None:
    """
    Reject one word of a flag item that sets an owned flag.

    :param str where: The file and place, for messages.
    :param str word: One shell word of an item of `flags`.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If the word is the context size or model flag.
    """
    name = word.partition("=")[0]
    attached = ATTACHED_VALUE.match(word)
    if name in CONTEXT_FLAGS or (attached and word[1] == "c"):
        raise ConfigError(
            f"{where}: flags: use context_length, not --ctx-size"
        )
    if name in MODEL_FLAGS or (attached and word[1] == "m"):
        raise ConfigError(f"{where}: flags: use file, not --model")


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
        ModelId.parse(join_id(base_id, name))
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


def parse_editor_roles(where: str, raw: Any) -> tuple[EditorRole, ...]:
    """
    Turn the raw `editor_roles` value into editor roles, in file order.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `editor_roles`, or None when absent.
    :returns: The roles; the default (chat, edit, apply) when absent.
    :rtype: tuple[EditorRole, ...]
    :raises ConfigError: If it is not a list, names an unknown role, is
        empty or repeats a role.
    """
    if raw is None:
        return DEFAULT_EDITOR_ROLES
    roles = parse_enum_list(
        where, "editor_roles", "editor role", raw, EditorRole
    )
    if not roles:
        raise ConfigError(f"{where}: editor_roles must not be empty")
    check_no_repeat(where, "editor_roles", "a role", roles)
    return roles


def parse_capabilities(
    where: str, raw: Any
) -> tuple[ModelCapability, ...] | None:
    """
    Turn the raw `capabilities` value into capabilities, in file order.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `capabilities`, or None when absent.
    :returns: The capabilities; None when absent (derive them), an empty
        tuple for an explicit `[]` (opt out).
    :rtype: tuple[ModelCapability, ...] | None
    :raises ConfigError: If it is not a list, names an unknown capability
        or repeats one.
    """
    if raw is None:
        return None
    found = parse_enum_list(
        where, "capabilities", "capability", raw, ModelCapability
    )
    check_no_repeat(where, "capabilities", "a capability", found)
    return found


def parse_enum_list[E: StrEnum](
    where: str, key: str, noun: str, raw: Any, kind: type[E]
) -> tuple[E, ...]:
    """
    Turn a raw list of names into members of an enum.

    :param str where: The file and entry, for messages.
    :param str key: The YAML key, for messages.
    :param str noun: What one item is, for messages.
    :param Any raw: The value of the key.
    :param type[E] kind: The enum the names must belong to.
    :returns: The members, in order.
    :rtype: tuple[E, ...]
    :raises ConfigError: If it is not a list or an item is unknown.
    """
    if not isinstance(raw, list):
        raise ConfigError(f"{where}: {key} must be a list")
    valid = tuple(member.value for member in kind)
    for name in raw:
        if name not in valid:
            known = ", ".join(valid)
            raise ConfigError(
                f"{where}: unknown {noun} '{name}' (expected one of {known})"
            )
    return tuple(kind(name) for name in raw)


def check_no_repeat(
    where: str, key: str, noun: str, items: tuple[Any, ...]
) -> None:
    """
    Reject a list that holds the same item twice.

    :param str where: The file and entry, for messages.
    :param str key: The YAML key, for messages.
    :param str noun: What one item is, with its article, for messages.
    :param tuple[Any, ...] items: The parsed items.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If an item repeats.
    """
    if len(set(items)) != len(items):
        raise ConfigError(f"{where}: {key} must not repeat {noun}")
