"""A ModelRegistry that reads its specs from a YAML file.

The file has one key, `models`, a list. Each entry has `alias`, `id` (the
name llama-swap serves the model under), `roles` (a list of `chat`, `code`
or `critic`) and, optionally, `context_length`. The order of the list
decides each role's default: the first model with the role.

The file is read once, when the registry is built, and never changes while
the process runs (the registry is read-only until Phase 4). Raw yaml and OS
errors never leave this module.

The file is ordered classes, then functions.
"""

from pathlib import Path
from typing import Any

import yaml

from crisol.config.settings import ConfigError
from crisol.domain.errors import ModelNotFound, NoModelForRole
from crisol.domain.models import ModelRole, ModelSpec


class YamlModelRegistry:
    """
    A `ModelRegistry` loaded from a YAML file.
    """

    def __init__(self, path: Path) -> None:
        """
        Read and validate the file.

        :param Path path: The models file.
        :returns: Nothing.
        :rtype: None
        :raises ConfigError: If the file is missing or invalid. The message
            names the file and, for a bad entry, its position.
        """
        self._specs = load_specs(path)

    def get(self, alias: str) -> ModelSpec:
        """
        Find a model by its alias.

        :param str alias: The alias to look up.
        :returns: The spec with that alias.
        :rtype: ModelSpec
        :raises ModelNotFound: If no spec has that alias.
        """
        for spec in self._specs:
            if spec.alias == alias:
                return spec
        raise ModelNotFound(alias)

    def list(self) -> tuple[ModelSpec, ...]:
        """
        List every registered model.

        :returns: The specs, in file order.
        :rtype: tuple[ModelSpec, ...]
        """
        return self._specs

    def default_for(self, role: ModelRole) -> ModelSpec:
        """
        Find the default model for a job.

        :param ModelRole role: The job.
        :returns: The first spec in the file whose roles contain `role`.
        :rtype: ModelSpec
        :raises NoModelForRole: If no spec has that role.
        """
        for spec in self._specs:
            if role in spec.roles:
                return spec
        raise NoModelForRole(role)


def load_specs(path: Path) -> tuple[ModelSpec, ...]:
    """
    Build the specs from the file, checking that aliases are unique.

    :param Path path: The models file.
    :returns: The specs in file order, not empty.
    :rtype: tuple[ModelSpec, ...]
    :raises ConfigError: If the file or an entry is invalid.
    """
    entries = read_entries(path)
    specs: list[ModelSpec] = []
    for position, entry in enumerate(entries, start=1):
        spec = build_spec(path, position, entry)
        if spec.alias in {known.alias for known in specs}:
            raise ConfigError(
                f"{path}: entry {position}: duplicate alias '{spec.alias}'"
            )
        specs.append(spec)
    return tuple(specs)


def read_entries(path: Path) -> list[Any]:
    """
    Take the `models` list out of the file.

    :param Path path: The models file.
    :returns: The raw entries, not empty.
    :rtype: list[Any]
    :raises ConfigError: If the file cannot be read, is not YAML, or has
        no non-empty `models` list.
    """
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: cannot read: {error}") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"{path}: invalid YAML: {error}") from error
    entries = document.get("models") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path}: 'models' must be a non-empty list")
    return entries


def build_spec(path: Path, position: int, entry: Any) -> ModelSpec:
    """
    Build one spec from its raw entry.

    :param Path path: The file, for messages.
    :param int position: The entry's place in the list, from 1.
    :param Any entry: One item of `models`.
    :returns: The spec.
    :rtype: ModelSpec
    :raises ConfigError: If a field is missing, has the wrong type or is
        out of range.
    """
    where = f"{path}: entry {position}"
    if not isinstance(entry, dict):
        raise ConfigError(f"{where}: must be a mapping")
    alias = entry.get("alias")
    runtime_id = entry.get("id")
    if not isinstance(alias, str):
        raise ConfigError(f"{where}: alias must be text")
    if not isinstance(runtime_id, str):
        raise ConfigError(f"{where}: id must be text")
    roles = parse_roles(where, entry.get("roles"))
    context_length = parse_context_length(where, entry.get("context_length"))
    try:
        return ModelSpec(alias, runtime_id, roles, context_length)
    except ValueError as error:
        raise ConfigError(f"{where}: {error}") from error


def parse_roles(where: str, raw: Any) -> frozenset[ModelRole]:
    """
    Turn the raw `roles` value into roles.

    :param str where: The file and entry, for messages.
    :param Any raw: The value of `roles`.
    :returns: The roles. May be empty; `ModelSpec` rejects that.
    :rtype: frozenset[ModelRole]
    :raises ConfigError: If it is not a list or names an unknown role.
    """
    if not isinstance(raw, list):
        raise ConfigError(f"{where}: roles must be a list")
    valid = tuple(role.value for role in ModelRole)
    for name in raw:
        if name not in valid:
            known = ", ".join(valid)
            raise ConfigError(
                f"{where}: unknown role '{name}' (expected one of {known})"
            )
    return frozenset(ModelRole(name) for name in raw)


def parse_context_length(where: str, raw: Any) -> int | None:
    """
    Check the optional `context_length` value.

    :param str where: The file and entry, for messages.
    :param Any raw: The value, or None when absent.
    :returns: The number, or None.
    :rtype: int | None
    :raises ConfigError: If it is present and not an integer.
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigError(f"{where}: context_length must be int")
    return raw
