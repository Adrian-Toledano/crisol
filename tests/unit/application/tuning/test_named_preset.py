"""Tests for writing the chosen settings as a named preset (Phase 7).

The file is ordered constants, then tests.
"""

from dataclasses import replace

import pytest

from crisol.application.tuning.named_preset import write_named_preset
from crisol.application.tuning.tools import TuneError
from crisol.domain.models import Preset
from crisol.domain.tuning import RunSetting
from tests.unit.application.tuning.preset_fakes import (
    BASE_CONTEXT,
    BASE_ID,
    make_base,
    make_disk,
    make_tools,
)

CHOSEN = RunSetting(("--flash-attn on",), 8192)


def test_the_chosen_settings_become_a_new_named_preset() -> None:
    """
    Write flags and context under the given name.

    :returns: None; a pass means the preset exists and the id is
        reported.
    :rtype: None
    """
    disk = make_disk()
    report = write_named_preset(make_tools(disk).edit, BASE_ID, "fast", CHOSEN)
    assert report.model_id == f"{BASE_ID}:fast"
    assert disk.specs[0].presets == (
        Preset("fast", ("--flash-attn on",), 8192),
    )


def test_a_setting_with_no_context_keeps_the_models_own() -> None:
    """
    Fill the context from the base when the setting has none.

    :returns: None; a pass means the preset carries the base context.
    :rtype: None
    """
    disk = make_disk()
    write_named_preset(
        make_tools(disk).edit, BASE_ID, "fast", RunSetting(("--x",))
    )
    assert disk.specs[0].presets[0].context_length == BASE_CONTEXT


def test_an_existing_preset_is_never_overwritten() -> None:
    """
    Refuse a name that is already taken and leave the file alone.

    :returns: None; a pass means a `TuneError` and no write.
    :rtype: None
    """
    taken = Preset("fast", ("--old",), 1024)
    disk = make_disk(make_base(BASE_ID, (taken,)))
    with pytest.raises(TuneError, match="already exists"):
        write_named_preset(make_tools(disk).edit, BASE_ID, "fast", CHOSEN)
    assert disk.writes == 0
    assert disk.specs[0].presets == (taken,)


def test_the_scratch_name_is_reserved() -> None:
    """
    Refuse `tune` as a name for the real preset.

    :returns: None; a pass means a `TuneError` and no write.
    :rtype: None
    """
    disk = make_disk()
    with pytest.raises(TuneError, match="reserved"):
        write_named_preset(make_tools(disk).edit, BASE_ID, "tune", CHOSEN)
    assert disk.writes == 0


def test_an_unknown_model_is_a_readable_error() -> None:
    """
    Name the missing model.

    :returns: None; a pass means a `TuneError` mentions the model.
    :rtype: None
    """
    with pytest.raises(TuneError, match="nope-8b-q4_k_m"):
        write_named_preset(
            make_tools(make_disk()).edit, "nope-8b-q4_k_m", "fast", CHOSEN
        )


def test_a_name_with_a_bad_character_is_a_readable_error() -> None:
    """
    Turn an invalid preset name into a `TuneError`.

    :returns: None; a pass means a `TuneError` and no write.
    :rtype: None
    """
    disk = make_disk()
    with pytest.raises(TuneError, match="name"):
        write_named_preset(make_tools(disk).edit, BASE_ID, "a b", CHOSEN)
    assert disk.writes == 0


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
    edit = replace(make_tools(make_disk()).edit, read_text=raise_os_error)
    with pytest.raises(TuneError, match=r"cannot write the preset.*disk gone"):
        write_named_preset(edit, BASE_ID, "fast", CHOSEN)


def test_a_file_that_cannot_be_written_is_a_readable_error() -> None:
    """
    Turn a failed write into a `TuneError`.

    :returns: None; a pass means a `TuneError` that says what failed.
    :rtype: None
    """
    edit = replace(make_tools(make_disk()).edit, write_models=raise_on_write)
    with pytest.raises(TuneError, match=r"cannot write the preset.*read-only"):
        write_named_preset(edit, BASE_ID, "fast", CHOSEN)


def test_an_unknown_model_is_called_not_registered() -> None:
    """
    The message says the model is not registered.

    :returns: None; a pass means the words are in the message.
    :rtype: None
    """
    with pytest.raises(TuneError, match="'nope' is not registered"):
        write_named_preset(
            make_tools(make_disk()).edit, "nope", "fast", CHOSEN
        )
