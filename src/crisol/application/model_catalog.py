"""The models of `models.yaml` as the `model` commands see them.

Pure functions over plain values: the CLI reads the registry and the store
and passes the results in.

The file is ordered classes, then functions.
"""

from dataclasses import dataclass

from crisol.domain.errors import ModelNotFound
from crisol.domain.model_files import ModelFile
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec, SharedSettings


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    """
    Every registered base model and the shared settings of the file.

    :ivar tuple[ModelSpec, ...] specs: The base models, each with its
        presets attached, in file order.
    :ivar SharedSettings shared: The file's `shared` block.
    """

    specs: tuple[ModelSpec, ...]
    shared: SharedSettings


@dataclass(frozen=True, slots=True)
class FileState:
    """
    Whether a model's GGUF file is on disk.

    :ivar str status: "present", "missing" (named but not on disk) or
        "unset" (the spec names no file).
    :ivar int | None size_bytes: The size when present, else None.
    """

    status: str
    size_bytes: int | None


def all_entries(catalog: ModelCatalog) -> tuple[ModelSpec, ...]:
    """
    List every base model, each followed by its merged presets.

    :param ModelCatalog catalog: The catalog.
    :returns: The effective specs, one per runtime id.
    :rtype: tuple[ModelSpec, ...]
    """
    entries: list[ModelSpec] = []
    for spec in catalog.specs:
        entries.append(spec)
        for preset in spec.presets:
            entries.append(spec.with_preset(preset.name))
    return tuple(entries)


def find_entry(catalog: ModelCatalog, model_id: ModelId) -> ModelSpec:
    """
    Find the effective spec of a full id.

    :param ModelCatalog catalog: The catalog.
    :param ModelId model_id: `<base>` or `<base>:<preset>`.
    :returns: The base spec, or the base merged with the preset.
    :rtype: ModelSpec
    :raises ModelNotFound: If the base or the preset is not registered.
        The message names the whole id.
    """
    wanted = str(model_id)
    for spec in all_entries(catalog):
        if spec.runtime_id == wanted:
            return spec
    raise ModelNotFound(wanted)


def file_state(spec: ModelSpec, files: tuple[ModelFile, ...]) -> FileState:
    """
    Look the spec's file up among the files on disk, by name.

    :param ModelSpec spec: The model.
    :param tuple[ModelFile, ...] files: What the store lists.
    :returns: Its state.
    :rtype: FileState
    """
    if spec.file is None:
        return FileState("unset", None)
    for model_file in files:
        if model_file.name == spec.file:
            return FileState("present", model_file.size_bytes)
    return FileState("missing", None)
