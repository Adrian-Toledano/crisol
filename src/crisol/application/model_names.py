"""Turn a name typed by the user into the id the server knows.

A name is an alias, a runtime id, or `<base>:<preset>` where the base is
either of those and the preset is one of the base model's presets
(ADR-0027).
"""

from crisol.domain.errors import ModelNotFound
from crisol.domain.model_ids import join_id
from crisol.domain.models import PRESET_SEPARATOR, ModelSpec
from crisol.domain.ports import ModelRegistry


def resolve_runtime_id(registry: ModelRegistry, name: str) -> str:
    """
    Find the runtime id to send to the server for a name.

    :param ModelRegistry registry: The model catalog.
    :param str name: An alias, a runtime id, or `<base>:<preset>`.
    :returns: The runtime id; for a preset, the full `<base id>:<preset>`.
    :rtype: str
    :raises ModelNotFound: If the base or the preset is unknown. For a
        name with a preset, the message says which part.
    """
    base, separator, preset = name.partition(PRESET_SEPARATOR)
    spec = _find_base(registry, base, name if separator else None)
    if not separator:
        return spec.runtime_id
    known = [item.name for item in spec.presets]
    if preset not in known:
        listing = ", ".join(known) or "none"
        raise ModelNotFound(
            f"{name} (unknown preset {preset!r}; known presets: {listing})"
        )
    return join_id(spec.runtime_id, preset)


def _find_base(
    registry: ModelRegistry, base: str, name: str | None
) -> ModelSpec:
    """
    Find a spec by alias, then by runtime id.

    :param ModelRegistry registry: The model catalog.
    :param str base: The part of the name before the colon.
    :param str | None name: The whole name when it has a preset, for the
        error; None for a plain name.
    :returns: The base spec.
    :rtype: ModelSpec
    :raises ModelNotFound: If no spec matches.
    """
    for spec in registry.list():
        if base in (spec.alias, spec.runtime_id):
            return spec
    if name is None:
        raise ModelNotFound(base)
    raise ModelNotFound(f"{name} (unknown model {base!r})")
