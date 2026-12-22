"""Tab completion of model ids and `<id>:<preset>` for the CLI.

Typer calls `complete_model` while the user presses TAB, so it must be
quick and must never print or raise: any error gives no candidates.

The file is ordered constants, then functions.
"""

from crisol.bootstrap.ports import build_registry
from crisol.config.settings import load_settings
from crisol.domain.model_ids import ID_SEPARATOR
from crisol.domain.models import ModelSpec


def complete_model(incomplete: str) -> list[str]:
    """
    List the model ids and presets that start with the typed text.

    Without a colon the candidates are the aliases and runtime ids. With
    one, they are `<typed id>:<preset>` for the presets of that model.

    :param str incomplete: The text typed so far.
    :returns: The matching candidates, or an empty list on any error.
    :rtype: list[str]
    """
    try:
        specs = build_registry(load_settings()).list()
        return matching(candidates(specs, incomplete), incomplete)
    except Exception:
        return []


def candidates(specs: tuple[ModelSpec, ...], incomplete: str) -> list[str]:
    """
    Choose the step of the completion from the typed text.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param str incomplete: The text typed so far.
    :returns: Every id, or every preset of the model named before `:`.
    :rtype: list[str]
    """
    if ID_SEPARATOR not in incomplete:
        return model_ids(specs)
    typed_base = incomplete.partition(ID_SEPARATOR)[0]
    return preset_ids(specs, typed_base)


def model_ids(specs: tuple[ModelSpec, ...]) -> list[str]:
    """
    List the aliases and runtime ids, without repeats.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :returns: The names, in registry order.
    :rtype: list[str]
    """
    names: dict[str, None] = {}
    for spec in specs:
        names[spec.alias] = None
        names[spec.runtime_id] = None
    return list(names)


def preset_ids(specs: tuple[ModelSpec, ...], typed_base: str) -> list[str]:
    """
    List `<typed_base>:<preset>` for the model the base names.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param str typed_base: An alias or runtime id, as typed.
    :returns: One id per preset; empty when the model is unknown.
    :rtype: list[str]
    """
    return [
        f"{typed_base}{ID_SEPARATOR}{preset.name}"
        for spec in specs
        if typed_base in (spec.alias, spec.runtime_id)
        for preset in spec.presets
    ]


def matching(names: list[str], incomplete: str) -> list[str]:
    """
    Keep the names that start with the typed text.

    :param list[str] names: The candidates.
    :param str incomplete: The text typed so far.
    :returns: The names that match, in the same order.
    :rtype: list[str]
    """
    return [name for name in names if name.startswith(incomplete)]
