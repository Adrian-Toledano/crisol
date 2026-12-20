"""Tests for the scratch preset `<model>:tune` (Phase 7, P Presets).

The file is ordered constants, then tests.
"""

from crisol.application.tuning.scratch_preset import (
    SCRATCH_NAME,
    clean_leftovers,
    clean_scratch,
    find_leftovers,
    scratch_id,
)
from crisol.domain.models import ModelSpec, Preset
from tests.unit.application.tuning.preset_fakes import (
    BASE_ID,
    OTHER_ID,
    make_base,
    make_disk,
    make_tools,
)

SCRATCH = f"{BASE_ID}:tune"
OLD = Preset("tune", ("--old",), 1024)


def scratch_of(
    disk_specs: tuple[ModelSpec, ...], base: str = BASE_ID
) -> Preset | None:
    """
    Find the scratch preset of a base in some specs.

    :param tuple disk_specs: The registered specs.
    :param str base: The base id.
    :returns: The preset, or None.
    :rtype: Preset | None
    """
    for spec in disk_specs:
        for preset in spec.presets:
            if spec.runtime_id == base and preset.name == SCRATCH_NAME:
                return preset
    return None


def test_the_scratch_id_is_the_model_with_the_reserved_name() -> None:
    """
    Name the scratch preset.

    :returns: None; a pass means the id is `<model>:tune`.
    :rtype: None
    """
    assert str(scratch_id(BASE_ID)) == SCRATCH


def test_no_leftover_is_reported_on_a_clean_file() -> None:
    """
    Report nothing when no tune preset exists.

    :returns: None; a pass means the list is empty.
    :rtype: None
    """
    tools = make_tools(make_disk())
    assert find_leftovers(tools.edit) == ()


def test_a_leftover_scratch_preset_is_reported_for_every_model() -> None:
    """
    List each model that still has a tune preset.

    :returns: None; a pass means both ids are named, in file order.
    :rtype: None
    """
    disk = make_disk(
        make_base(BASE_ID, (OLD,)),
        make_base(OTHER_ID, (OLD, Preset("fast", (), None, 60))),
    )
    found = find_leftovers(make_tools(disk).edit)
    assert found == (SCRATCH, f"{OTHER_ID}:tune")


def test_cleaning_removes_every_leftover_and_keeps_other_presets() -> None:
    """
    Remove only the tune presets.

    :returns: None; a pass means the named preset stays and tune goes.
    :rtype: None
    """
    keep = Preset("fast", (), None, 60)
    disk = make_disk(make_base(BASE_ID, (OLD, keep)))
    removed = clean_leftovers(make_tools(disk))
    assert removed == (SCRATCH,)
    assert disk.specs[0].presets == (keep,)


def test_cleaning_a_clean_file_writes_nothing() -> None:
    """
    Do not touch the file when there is nothing to clean.

    :returns: None; a pass means no write happened.
    :rtype: None
    """
    disk = make_disk()
    assert clean_leftovers(make_tools(disk)) == ()
    assert disk.writes == 0


def test_clean_scratch_removes_the_preset_and_says_so() -> None:
    """
    End an experiment by removing the scratch preset.

    :returns: None; a pass means it is gone and True came back, then
        False on the second call.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (OLD,)))
    tools = make_tools(disk)
    assert clean_scratch(tools, BASE_ID) is True
    assert scratch_of(disk.specs) is None
    assert clean_scratch(tools, BASE_ID) is False
