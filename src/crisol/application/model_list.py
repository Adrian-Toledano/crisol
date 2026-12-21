"""The text of `crisol model list`: one row per base model and preset.

The file is ordered constants, then functions.
"""

from crisol.application.model_catalog import (
    ModelCatalog,
    all_entries,
    file_state,
)
from crisol.domain.model_files import ModelFile
from crisol.domain.models import ModelSpec, SharedSettings
from crisol.domain.sizes import GIB, MIB

HEADER = ("ID", "FILE", "SIZE", "CONTEXT", "ROLES", "TTL")
COLUMN_GAP = "  "


def render_list(
    catalog: ModelCatalog,
    files: tuple[ModelFile, ...],
    default_model: str | None = None,
) -> str:
    """
    Build the table: a header, then a row per base model and preset.

    The default model, when registered, comes first (with its presets) and
    is marked `(default)`; the rest keep the order of the models file.

    :param ModelCatalog catalog: The registered models.
    :param tuple[ModelFile, ...] files: The files on disk.
    :param str | None default_model: The alias `chat` uses by default.
    :returns: Left-aligned columns separated by two spaces, no colours.
    :rtype: str
    """
    rows = [
        build_row(spec, files, catalog.shared, default_model)
        for spec in all_entries(default_first(catalog, default_model))
    ]
    return format_table([HEADER, *rows])


def default_first(
    catalog: ModelCatalog, default_model: str | None
) -> ModelCatalog:
    """
    Move the default model to the front, keeping the order of the rest.

    :param ModelCatalog catalog: The registered models.
    :param str | None default_model: The default alias.
    :returns: The same catalog with the default spec first; unchanged when
        the alias is not registered.
    :rtype: ModelCatalog
    """
    chosen = tuple(s for s in catalog.specs if s.alias == default_model)
    rest = tuple(s for s in catalog.specs if s.alias != default_model)
    return ModelCatalog((*chosen, *rest), catalog.shared)


def build_row(
    spec: ModelSpec,
    files: tuple[ModelFile, ...],
    shared: SharedSettings,
    default_model: str | None,
) -> tuple[str, ...]:
    """
    Build the cells of one entry, in the order of `HEADER`.

    :param ModelSpec spec: The effective spec of the entry.
    :param tuple[ModelFile, ...] files: The files on disk.
    :param SharedSettings shared: Supplies the ttl default.
    :param str | None default_model: The alias to mark `(default)`.
    :returns: The cells.
    :rtype: tuple[str, ...]
    """
    state = file_state(spec, files)
    size = "-" if state.size_bytes is None else format_size(state.size_bytes)
    return (
        label_id(spec, default_model),
        state.status,
        size,
        format_optional(spec.context_length),
        ",".join(sorted(role.value for role in spec.roles)),
        format_ttl(spec.effective_ttl(shared.ttl)),
    )


def label_id(spec: ModelSpec, default_model: str | None) -> str:
    """
    Write the id, followed by `(default)` for the default base model.

    :param ModelSpec spec: The entry.
    :param str | None default_model: The default alias.
    :returns: The text of the ID cell.
    :rtype: str
    """
    is_default_base = spec.runtime_id == spec.alias == default_model
    return (
        f"{spec.runtime_id} (default)" if is_default_base else spec.runtime_id
    )


def format_table(rows: list[tuple[str, ...]]) -> str:
    """
    Pad each column to its widest cell and join the lines.

    :param list[tuple[str, ...]] rows: The rows, all with the same cells.
    :returns: The text, with no trailing spaces.
    :rtype: str
    """
    columns = zip(*rows, strict=True)
    widths = [max(len(cell) for cell in column) for column in columns]
    lines = []
    for row in rows:
        cells = [
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ]
        lines.append(COLUMN_GAP.join(cells).rstrip())
    return "\n".join(lines)


def format_size(size_bytes: int) -> str:
    """
    Write a size in MiB below one GiB and in GiB from there.

    :param int size_bytes: The size in bytes.
    :returns: Text such as "512.0 MiB" or "4.5 GiB".
    :rtype: str
    """
    if size_bytes < GIB:
        return f"{size_bytes / MIB:.1f} MiB"
    return f"{size_bytes / GIB:.1f} GiB"


def format_optional(value: int | None) -> str:
    """
    Write a number, or "-" when it is unknown.

    :param int | None value: The number.
    :returns: The text.
    :rtype: str
    """
    return "-" if value is None else str(value)


def format_ttl(ttl: int | None) -> str:
    """
    Write a ttl in seconds, or "none" when the model never unloads.

    :param int | None ttl: The effective ttl.
    :returns: The text.
    :rtype: str
    """
    return "none" if ttl is None else str(ttl)
