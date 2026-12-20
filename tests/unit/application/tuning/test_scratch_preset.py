"""Tests for the scratch preset `<model>:tune` (Phase 7, P Presets).

The file is ordered constants, then tests.
"""

import pytest

from crisol.application.tuning.scratch_preset import (
    SCRATCH_NAME,
    apply_setting,
    clean_leftovers,
    clean_scratch,
    find_leftovers,
    scratch_id,
)
from crisol.application.tuning.tools import TuneError
from crisol.domain.models import ModelSpec, Preset
from crisol.domain.tuning import RunSetting
from tests.unit.application.tuning.preset_fakes import (
    BASE_CONTEXT,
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


def test_applying_creates_the_preset_with_flags_and_context() -> None:
    """
    Write a new scratch preset from a run setting.

    :returns: None; a pass means flags and context are in the preset and
        the id is returned.
    :rtype: None
    """
    disk = make_disk()
    setting = RunSetting(("--flash-attn on",), 8192)
    model_id = apply_setting(make_tools(disk), BASE_ID, setting)
    assert str(model_id) == SCRATCH
    assert scratch_of(disk.specs) == Preset("tune", ("--flash-attn on",), 8192)


def test_applying_again_replaces_the_flags_and_context() -> None:
    """
    Change the scratch preset for the next run.

    :returns: None; a pass means the new values replace the old ones.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (OLD,)))
    setting = RunSetting(("--new",), 4096)
    apply_setting(make_tools(disk), BASE_ID, setting)
    assert scratch_of(disk.specs) == Preset("tune", ("--new",), 4096)


def test_applying_a_setting_without_flags_drops_the_old_flags() -> None:
    """
    Clear flags that the previous run set.

    :returns: None; a pass means no flag is left.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (OLD,)))
    apply_setting(make_tools(disk), BASE_ID, RunSetting((), 2048))
    assert scratch_of(disk.specs) == Preset("tune", (), 2048)


def test_a_setting_with_no_context_uses_the_models_own() -> None:
    """
    Keep the model's context when the setting gives none.

    :returns: None; a pass means the preset carries the base context.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (OLD,)))
    apply_setting(make_tools(disk), BASE_ID, RunSetting(("--x",)))
    assert scratch_of(disk.specs) == Preset("tune", ("--x",), BASE_CONTEXT)


def test_an_empty_setting_still_makes_a_preset() -> None:
    """
    Make the baseline run possible with no flags and no context.

    :returns: None; a pass means the preset exists with the base context.
    :rtype: None
    """
    disk = make_disk()
    apply_setting(make_tools(disk), BASE_ID, RunSetting(()))
    assert scratch_of(disk.specs) == Preset("tune", (), BASE_CONTEXT)


def test_applying_to_an_unknown_model_says_so() -> None:
    """
    Fail with a readable message for a model that is not registered.

    :returns: None; a pass means a `TuneError` names the model.
    :rtype: None
    """
    with pytest.raises(TuneError, match="nope-8b-q4_k_m"):
        apply_setting(
            make_tools(make_disk()), "nope-8b-q4_k_m", RunSetting(("--x",))
        )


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
