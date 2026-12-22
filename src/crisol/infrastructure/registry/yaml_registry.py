"""A ModelRegistry that reads its specs from a YAML file.

The file has `models`, a list, and optionally `shared`. Each entry has
`alias`, `id` (the name llama-swap serves the model under, a plain id with
no `:`), `roles` (a list of `chat`, `code` or `critic`) and, optionally,
`context_length`, `file` (the GGUF under the models dir), `source` (`repo`,
`file`, `revision`, for `pull`), `flags` (raw llama-server flags), `ttl`
(idle seconds before unloading), `editor_roles` (a non-empty list of
`chat`, `edit`, `apply` or `autocomplete`), `capabilities` (a list of
`tool_use`; absent derives it from `--jinja`, `[]` opts out) and `presets`
(name -> only the `flags`, `context_length` and `ttl` that differ; a preset
inherits the editor fields). `shared` holds `base`,
`health_check_timeout` and `ttl` (ADR-0024). An optional `routing` block is
read by `routing_reader`, not here (ADR-0038). An unknown key anywhere is a
`ConfigError`, and so is a duplicate alias or runtime id (presets included).
The order of the list decides each role's default: the first model with the
role.

`list()` and `get()` see base models only, each with its presets attached.
`resolve(ModelId)` returns the effective spec of `base:preset`; the config
generator expands the presets into entries (ADR-0027).

The file is read once, when the registry is built; this class never writes
it or reloads it while the process runs. Raw yaml and OS errors never leave
this module.

The file is ordered classes, then functions.
"""

from pathlib import Path
from typing import Any

from crisol.domain.errors import ConfigError, ModelNotFound, NoModelForRole
from crisol.domain.model_ids import ModelId, join_id
from crisol.domain.models import ModelRole, ModelSpec
from crisol.domain.routing import AUTO
from crisol.infrastructure.registry.fields import (
    check_keys,
    parse_capabilities,
    parse_editor_roles,
    parse_file,
    parse_flags,
    parse_int,
    parse_presets,
    parse_shared,
    parse_source,
)
from crisol.infrastructure.whole_number import is_count
from crisol.yaml_file import read_yaml_file

TOP_KEYS = frozenset({"models", "shared", "routing"})
ENTRY_KEYS = frozenset(
    {
        "alias",
        "id",
        "roles",
        "context_length",
        "file",
        "source",
        "flags",
        "presets",
        "ttl",
        "editor_roles",
        "capabilities",
    }
)


class YamlModelRegistry:
    """
    A `ModelRegistry` loaded from a YAML file.

    :ivar SharedSettings shared: The file's `shared` block; every value is
        None when the block is absent.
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
        document = read_document(path)
        self.shared = parse_shared(str(path), document.get("shared"))
        self._specs = build_specs(path, document)

    def resolve(self, model_id: ModelId) -> ModelSpec:
        """
        Find the effective spec of a model id.

        The ids are runtime ids: `<id>` gives the base spec and
        `<id>:<preset>` the base merged with that preset.

        :param ModelId model_id: The id to resolve.
        :returns: The base spec, or the merged spec of the preset.
        :rtype: ModelSpec
        :raises ModelNotFound: If the base or the preset does not exist.
            The message names the whole id.
        """
        for spec in self._specs:
            if spec.runtime_id == model_id.base:
                return self._with_preset(spec, model_id)
        raise ModelNotFound(str(model_id))

    def _with_preset(self, spec: ModelSpec, model_id: ModelId) -> ModelSpec:
        """
        Apply the id's preset to a base spec, if the id has one.

        :param ModelSpec spec: The base spec of the id.
        :param ModelId model_id: The id being resolved.
        :returns: The base spec, or the merged one.
        :rtype: ModelSpec
        :raises ModelNotFound: If the preset does not exist.
        """
        if model_id.preset is None:
            return spec
        try:
            return spec.with_preset(model_id.preset)
        except KeyError:
            raise ModelNotFound(str(model_id)) from None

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
    Build the specs from the file, checking aliases and ids are unique.

    :param Path path: The models file.
    :returns: The specs in file order, not empty.
    :rtype: tuple[ModelSpec, ...]
    :raises ConfigError: If the file or an entry is invalid.
    """
    return build_specs(path, read_document(path))


def build_specs(path: Path, document: dict[str, Any]) -> tuple[ModelSpec, ...]:
    """
    Build the specs from the document, checking aliases and ids are unique.

    :param Path path: The models file, for messages.
    :param dict[str, Any] document: The parsed file.
    :returns: The specs in file order, not empty.
    :rtype: tuple[ModelSpec, ...]
    :raises ConfigError: If an entry is invalid, or an alias or runtime id
        repeats.
    """
    entries = read_entries(path, document)
    specs: list[ModelSpec] = []
    for position, entry in enumerate(entries, start=1):
        spec = build_spec(path, position, entry)
        check_unique(f"{path}: entry {position}", spec, tuple(specs))
        specs.append(spec)
    return tuple(specs)


def check_unique(
    where: str, spec: ModelSpec, known: tuple[ModelSpec, ...]
) -> None:
    """
    Check that a spec reuses no alias or runtime id of the earlier ones.

    The runtime ids of the presets (`<id>:<preset>`) count as ids, and a
    preset id may not equal any alias.

    :param str where: The file and entry, for messages.
    :param ModelSpec spec: The new spec.
    :param tuple[ModelSpec, ...] known: The specs read before it.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: At the first repeated alias or id, naming it.
    """
    if spec.alias in {other.alias for other in known}:
        raise ConfigError(f"{where}: duplicate alias '{spec.alias}'")
    everyone = (*known, spec)
    ids = [name for other in everyone for name in runtime_ids(other)]
    aliases = {other.alias for other in everyone}
    for name in ids:
        if ids.count(name) > 1 or (":" in name and name in aliases):
            raise ConfigError(f"{where}: duplicate id '{name}'")


def runtime_ids(spec: ModelSpec) -> tuple[str, ...]:
    """
    List the runtime ids a spec serves: the base and one per preset.

    :param ModelSpec spec: A base spec.
    :returns: The base id, then `<id>:<preset>` for each preset.
    :rtype: tuple[str, ...]
    """
    presets = tuple(join_id(spec.runtime_id, p.name) for p in spec.presets)
    return (spec.runtime_id, *presets)


def read_document(path: Path) -> dict[str, Any]:
    """
    Read the file and check its top-level keys.

    :param Path path: The models file.
    :returns: The parsed mapping.
    :rtype: dict[str, Any]
    :raises ConfigError: If the file cannot be read, is not YAML, is not a
        mapping or has an unknown top-level key.
    """
    document = read_yaml_file(path, ConfigError)
    if not isinstance(document, dict):
        raise ConfigError(f"{path}: 'models' must be a non-empty list")
    check_keys(str(path), document, TOP_KEYS)
    return document


def read_entries(path: Path, document: dict[str, Any]) -> list[Any]:
    """
    Take the `models` list out of the document.

    :param Path path: The models file, for messages.
    :param dict[str, Any] document: The parsed file.
    :returns: The raw entries, not empty.
    :rtype: list[Any]
    :raises ConfigError: If there is no non-empty `models` list.
    """
    entries = document.get("models")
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
    check_keys(where, entry, ENTRY_KEYS)
    alias = entry.get("alias")
    runtime_id = entry.get("id")
    if not isinstance(alias, str):
        raise ConfigError(f"{where}: alias must be text")
    if alias == AUTO:
        raise ConfigError(
            f"{where}: alias '{AUTO}' is reserved for the model router"
        )
    if not isinstance(runtime_id, str):
        raise ConfigError(f"{where}: id must be text")
    check_plain_id(where, runtime_id)
    roles = parse_roles(where, entry.get("roles"))
    context_length = parse_context_length(where, entry.get("context_length"))
    try:
        return ModelSpec(
            alias,
            runtime_id,
            roles,
            context_length,
            file=parse_file(where, entry.get("file")),
            source=parse_source(where, entry.get("source")),
            flags=parse_flags(where, entry.get("flags")),
            presets=parse_presets(where, runtime_id, entry.get("presets")),
            ttl=parse_int(where, "ttl", entry.get("ttl")),
            editor_roles=parse_editor_roles(where, entry.get("editor_roles")),
            capabilities=parse_capabilities(where, entry.get("capabilities")),
        )
    except ValueError as error:
        raise ConfigError(f"{where}: {error}") from error


def check_plain_id(where: str, runtime_id: str) -> None:
    """
    Check that an entry id is a base id, with no preset part.

    :param str where: The file and entry, for messages.
    :param str runtime_id: The `id` value.
    :returns: Nothing.
    :rtype: None
    :raises ConfigError: If it is not a valid id or has a `:preset` part.
        A blank id is left to `ModelSpec`, which names the field.
    """
    if not runtime_id.strip():
        return
    try:
        plain = ModelId.parse(runtime_id).preset is None
    except ValueError as error:
        raise ConfigError(
            f"{where}: id must be a plain model id: {error}"
        ) from error
    if not plain:
        raise ConfigError(
            f"{where}: id must be a plain model id, got '{runtime_id}'"
        )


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
    if not is_count(raw):
        raise ConfigError(f"{where}: context_length must be int")
    return raw
