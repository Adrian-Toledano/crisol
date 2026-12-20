"""Tests for the scratch preset `<model>:tune` (Phase 7, P Presets).

The file is ordered constants, then tests.
"""

from dataclasses import replace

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


def raise_os_error() -> str:
    """
    Fail like a file that cannot be read.

    :returns: Never.
    :rtype: str
    :raises OSError: Always.
    """
    raise OSError("disk gone")


def raise_on_write(_text: str) -> None:
    """
    Fail like a file that cannot be written.

    :param str _text: The text that would be written.
    :returns: Never.
    :rtype: None
    :raises OSError: Always.
    """
    raise OSError("read-only file")


def test_a_file_that_cannot_be_read_is_a_readable_error() -> None:
    """
    Turn an unreadable `models.yaml` into a `TuneError`.

    :returns: None; a pass means a `TuneError` that says what failed.
    :rtype: None
    """
    tools = make_tools(make_disk())
    broken = replace(tools, edit=replace(tools.edit, read_text=raise_os_error))
    with pytest.raises(TuneError, match=r"scratch preset.*disk gone"):
        apply_setting(broken, BASE_ID, RunSetting(("--x",)))


def test_a_file_that_cannot_be_written_is_a_readable_error() -> None:
    """
    Turn a failed write into a `TuneError`.

    :returns: None; a pass means a `TuneError` that says what failed.
    :rtype: None
    """
    tools = make_tools(make_disk())
    edit = replace(tools.edit, write_models=raise_on_write)
    with pytest.raises(TuneError, match=r"scratch preset.*read-only"):
        apply_setting(replace(tools, edit=edit), BASE_ID, RunSetting(("--x",)))


def test_an_unknown_model_is_called_not_registered() -> None:
    """
    The message says the model is not registered.

    :returns: None; a pass means the words are in the message.
    :rtype: None
    """
    with pytest.raises(TuneError, match="'nope' is not registered"):
        apply_setting(make_tools(make_disk()), "nope", RunSetting(("--x",)))


def test_two_leftovers_are_both_removed() -> None:
    """
    Cleaning goes through every model that has a tune preset.

    :returns: None; a pass means both ids come back and neither model has
        a tune preset afterwards.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (OLD,)), make_base(OTHER_ID, (OLD,)))
    removed = clean_leftovers(make_tools(disk))
    assert removed == (SCRATCH, f"{OTHER_ID}:tune")
    assert scratch_of(disk.specs, BASE_ID) is None
    assert scratch_of(disk.specs, OTHER_ID) is None


def test_only_the_model_asked_for_is_cleaned() -> None:
    """
    Cleaning one model leaves another model's tune preset alone.

    :returns: None; a pass means the other preset stays and a missing one
        gives False.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID), make_base(OTHER_ID, (OLD,)))
    assert clean_scratch(make_tools(disk), BASE_ID) is False
    assert scratch_of(disk.specs, OTHER_ID) == OLD
    assert disk.writes == 0


@pytest.mark.parametrize(
    ("old_flags", "new_flags", "writes"),
    [
        (("--old",), (), 2),
        ((), (), 1),
        (("--old",), ("--new",), 1),
        ((), ("--new",), 1),
    ],
)
def test_a_preset_is_recreated_only_to_clear_flags(
    old_flags: tuple[str, ...], new_flags: tuple[str, ...], writes: int
) -> None:
    """
    Removing and adding again takes two writes; an edit takes one.

    :param tuple[str, ...] old_flags: The flags the preset holds.
    :param tuple[str, ...] new_flags: The flags to apply.
    :param int writes: The expected number of file writes.
    :returns: None; a pass means two writes only for old flags to none.
    :rtype: None
    """
    disk = make_disk(make_base(BASE_ID, (Preset("tune", old_flags, 1024),)))
    apply_setting(make_tools(disk), BASE_ID, RunSetting(new_flags, 2048))
    assert disk.writes == writes
    assert scratch_of(disk.specs) == Preset("tune", new_flags, 2048)
