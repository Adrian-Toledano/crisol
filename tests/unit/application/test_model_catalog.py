"""Tests for the model catalog and its file lookup.

The file is ordered constants, functions, then tests.
"""

import pytest

from crisol.application.model_catalog import (
    ModelCatalog,
    all_entries,
    file_state,
    find_entry,
)
from crisol.domain.errors import ModelNotFound
from crisol.domain.model_files import ModelFile
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings

LONG = Preset("long", ("--no-mmap",), 32768, 300)


def make_spec(
    runtime_id: str = "m-8b-q4",
    file: str | None = "m.gguf",
    presets: tuple[Preset, ...] = (LONG,),
) -> ModelSpec:
    """
    Build a base spec.

    :param str runtime_id: The runtime id (and alias).
    :param str | None file: The GGUF file name.
    :param tuple[Preset, ...] presets: The presets.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias=runtime_id,
        runtime_id=runtime_id,
        roles=frozenset({ModelRole.CHAT}),
        context_length=16384,
        file=file,
        ttl=600,
        presets=presets,
    )


def make_catalog() -> ModelCatalog:
    """
    Build a catalog with two models, the first with a preset.

    :returns: The catalog.
    :rtype: ModelCatalog
    """
    specs = (make_spec(), make_spec("other", "o.gguf", ()))
    return ModelCatalog(specs, SharedSettings(ttl=900))


def test_entries_list_each_base_then_its_presets() -> None:
    """
    Every base and every preset is one entry, a preset right after its base.

    :returns: Nothing. Passes when the runtime ids are in that order.
    :rtype: None
    """
    ids = [spec.runtime_id for spec in all_entries(make_catalog())]
    assert ids == ["m-8b-q4", "m-8b-q4:long", "other"]


def test_find_entry_returns_the_merged_preset() -> None:
    """
    A `base:preset` id gives the base merged with the preset.

    :returns: Nothing. Passes when context and ttl come from the preset.
    :rtype: None
    """
    spec = find_entry(make_catalog(), ModelId.parse("m-8b-q4:long"))
    assert (spec.context_length, spec.ttl) == (32768, 300)


def test_find_entry_returns_the_base() -> None:
    """
    A base id gives the base spec itself.

    :returns: Nothing. Passes when the context is the base one.
    :rtype: None
    """
    spec = find_entry(make_catalog(), ModelId.parse("m-8b-q4"))
    assert spec.context_length == 16384


@pytest.mark.parametrize("text", ["nope", "m-8b-q4:nope", "other:long"])
def test_find_entry_rejects_unknown_ids(text: str) -> None:
    """
    An unknown base, or a preset the base lacks, raises `ModelNotFound`.

    :param str text: The id text.
    :returns: Nothing. Passes when the error names the whole id.
    :rtype: None
    """
    with pytest.raises(ModelNotFound, match=text):
        find_entry(make_catalog(), ModelId.parse(text))


def test_file_state_present_missing_and_unset() -> None:
    """
    A file is present when the store lists its name, else missing; no file
    name means unset.

    :returns: Nothing. Passes when each case gives its status and size.
    :rtype: None
    """
    files = (ModelFile("m.gguf", 123),)
    present = file_state(make_spec(), files)
    missing = file_state(make_spec(file="x.gguf"), files)
    unset = file_state(make_spec(file=None), files)
    assert (present.status, present.size_bytes) == ("present", 123)
    assert (missing.status, missing.size_bytes) == ("missing", None)
    assert (unset.status, unset.size_bytes) == ("unset", None)
