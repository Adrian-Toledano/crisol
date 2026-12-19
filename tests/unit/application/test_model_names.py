"""Tests for turning a model name into a runtime id (ADR-0027).

The file is ordered constants, classes, functions, then tests.
"""

import pytest

from crisol.application.model_names import resolve_runtime_id
from crisol.domain.errors import ModelNotFound
from crisol.domain.models import ModelRole, ModelSpec, Preset
from crisol.infrastructure.fakes.registry import InMemoryRegistry

LONG = Preset("long", ("--ctx-size", "9"), None)
SPEC = ModelSpec(
    "small",
    "qwen-1b-q8_0",
    frozenset({ModelRole.CHAT}),
    None,
    presets=(LONG,),
)
REGISTRY = InMemoryRegistry((SPEC,))


def test_alias_gives_the_runtime_id() -> None:
    """
    An alias resolves to its runtime id.

    :returns: Nothing. Passes when the runtime id comes back.
    :rtype: None
    """
    assert resolve_runtime_id(REGISTRY, "small") == "qwen-1b-q8_0"


def test_base_runtime_id_is_accepted() -> None:
    """
    The runtime id of a registered model resolves to itself.

    :returns: Nothing. Passes when the same id comes back.
    :rtype: None
    """
    assert resolve_runtime_id(REGISTRY, "qwen-1b-q8_0") == "qwen-1b-q8_0"


@pytest.mark.parametrize("base", ["small", "qwen-1b-q8_0"])
def test_preset_id_keeps_the_full_id(base: str) -> None:
    """
    `<base>:<preset>` gives the full runtime id of the preset.

    :param str base: The alias or the runtime id of the base.
    :returns: Nothing. Passes when the id ends with the preset.
    :rtype: None
    """
    assert resolve_runtime_id(REGISTRY, f"{base}:long") == (
        "qwen-1b-q8_0:long"
    )


def test_unknown_preset_names_the_preset() -> None:
    """
    A known base with an unknown preset says the preset is unknown.

    :returns: Nothing. Passes when the message names the preset.
    :rtype: None
    """
    with pytest.raises(ModelNotFound, match="unknown preset 'big'"):
        resolve_runtime_id(REGISTRY, "small:big")


def test_unknown_preset_lists_the_known_presets() -> None:
    """
    The error for an unknown preset lists the presets the base has.

    :returns: Nothing. Passes when the message holds `known presets: long`.
    :rtype: None
    """
    with pytest.raises(ModelNotFound, match="known presets: long"):
        resolve_runtime_id(REGISTRY, "small:big")


def test_unknown_base_names_the_base() -> None:
    """
    An unknown base with a preset says the base is unknown.

    :returns: Nothing. Passes when the message names the base.
    :rtype: None
    """
    with pytest.raises(ModelNotFound, match="unknown model 'nope'"):
        resolve_runtime_id(REGISTRY, "nope:long")


def test_unknown_plain_name_raises() -> None:
    """
    A plain unknown name raises ModelNotFound with the name.

    :returns: Nothing. Passes when the error carries the name.
    :rtype: None
    """
    with pytest.raises(ModelNotFound) as caught:
        resolve_runtime_id(REGISTRY, "nope")

    assert caught.value.model == "nope"
